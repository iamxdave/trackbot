"""Boty strategii long/short na żywo – NA NIBY (paper) na danych Binance USDⓈ-M futures w czasie rzeczywistym.

- kilka botów naraz (config trend.bots, ID z data/bots/), każdy z własnym kapitałem i wielkością pozycji
- logika decyzji: trackbot.trend_trader.TrendTrader (1:1 z backtestem, sprawdzone testem)
- dane: WebSocket fstream (świece 15m + najlepsza cena kupna/sprzedaży do stopów), funding z premiumIndex
- stan w data/trend_state.json; po restarcie każdy bot nadrabia przerwę świeca po świecy (stopy, wyjścia)
- kill switch: plik data/STOP blokuje nowe pozycje
Prawdziwe zlecenia na futures NIE są tu zaimplementowane – najpierw kilka tygodni na niby (porównanie z backtestem).
"""
from __future__ import annotations

import asyncio
import json
import logging

import aiohttp
import numpy as np
import websockets

from trackbot.bars import BarCosts
from trackbot.config import DATA_DIR
from trackbot.core.models import Fill, Side, now_ms
from trackbot.data.history import DEFAULT_FUTURES_REST, _download_rest, history_path, load_history
from trackbot.data.storage import Storage
from trackbot.notify.telegram import Notifier
from trackbot.sizing import Sizing
from trackbot.strategy.trend import TrendParams
from trackbot.trend_trader import BASE_KEYS, TrendTrader

log = logging.getLogger("trend")
STEP = 900_000  # 15m


def _main_candidate(cfg: dict) -> tuple[str, object, Sizing]:
    path = DATA_DIR / "trend_population.json"
    if not path.exists():
        raise SystemExit("Brak data/trend_population.json – uruchom: python -m trackbot research --stage final")
    p = TrendParams.from_dict(json.loads(path.read_text(encoding="utf-8"))["genomes"][0]["params"])
    risk = float(cfg["trend"]["risk_per_trade"])
    return "trend-main", p, Sizing(risk=risk, max_leverage=float(cfg["research"]["max_leverage"]))


def _rows_to_arrays(rows: list[list]) -> dict[str, np.ndarray]:
    a = np.array([[float(x) for x in r[:7]] for r in rows]) if rows else np.zeros((0, 7))
    return {"open_time": a[:, 0].astype(np.int64), "open": a[:, 1], "high": a[:, 2], "low": a[:, 3],
            "close": a[:, 4], "volume": a[:, 5], "taker_buy": a[:, 6]}


class TrendRunner:
    def __init__(self, cfg: dict):
        from trackbot.bots import load_bot

        self.cfg = cfg
        tc, rc = cfg["trend"], cfg["research"]
        self.symbols: list[str] = tc["symbols"]
        ids = tc.get("bots") or []
        self.bots = [load_bot(b)[:3] for b in ids] if ids else [_main_candidate(cfg)]
        c = rc["costs"]
        costs = BarCosts(float(c["fee_rate"]), float(c["slippage_bps"]), float(c["half_spread_bps"]))
        per = float(tc["start_cash"]) / len(self.symbols)
        self.traders: dict[tuple[str, str], TrendTrader] = {
            (bid, s): TrendTrader(s, p, costs, per, sizing=sz) for bid, p, sz in self.bots for s in self.symbols}
        self.rest = cfg["exchange"].get("futures_rest_url", DEFAULT_FUTURES_REST).rstrip("/")
        self.ws_url = tc["ws_url"]
        self.warmup_days = int(tc["warmup_days"])
        self.state_path = DATA_DIR / "trend_state.json"
        self.storage = Storage(DATA_DIR / "trackbot.db")
        self.notifier = Notifier(cfg)
        self.stop_file = DATA_DIR / "STOP"
        self.forming: dict[str, int] = {}
        self.last_bar: dict[str, int] = {}
        self.funding: dict[str, tuple[int, float]] = {}   # symbol -> (następne rozliczenie, przewidywana stawka)
        self.lock = asyncio.Lock()

    def _of(self, sym: str) -> list[tuple[str, TrendTrader]]:
        return [(b, tr) for (b, s), tr in self.traders.items() if s == sym]

    # ---------- start ----------
    async def run(self) -> None:
        for bid, p, sz in self.bots:
            log.info("Bot %s NA NIBY: %s | %s", bid, p.describe(), sz.label())
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as s:
            self.session = s
            await self._warmup()
            await asyncio.gather(self._ws_loop(), self._periodic(), self.notifier.run())

    async def _fetch(self, sym: str, start_ms: int) -> dict[str, np.ndarray]:
        return _rows_to_arrays(await _download_rest(self.cfg, sym, start_ms, self.session, "um", "15m"))

    async def _warmup(self) -> None:
        state = json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path.exists() else {}
        saved = state.get("traders", {})
        for sym in self.symbols:
            since = now_ms() - self.warmup_days * 86_400_000
            hist = {k: np.array([]) for k in BASE_KEYS}
            if history_path(sym, "15m", "um").exists():
                h = load_history(sym, "15m", "um")
                keep = h["open_time"] >= since
                hist = {k: h[k][keep] for k in BASE_KEYS}
            start = int(hist["open_time"][-1]) + STEP if len(hist["open_time"]) else since
            fresh = await self._fetch(sym, start)
            arr = {k: np.concatenate([hist[k], fresh[k]]) for k in BASE_KEYS}
            self.last_bar[sym] = int(arr["open_time"][-1])
            for bid, tr in self._of(sym):
                st = saved.get(f"{bid}|{sym}") or (saved.get(sym) if bid == "trend-main" else None)
                if st:
                    tr.load_state(st)
                    cut = int(np.searchsorted(arr["open_time"], st.get("last_bar", 0), side="right"))
                else:
                    cut = len(arr["open_time"])
                tr.add_history({k: arr[k][:cut] for k in BASE_KEYS})
                for i in range(cut, len(arr["open_time"])):   # nadrabianie przerwy od ostatniego zapisu
                    self._handle(bid, tr.on_bar_open(int(arr["open_time"][i]), float(arr["open"][i])))
                    self._handle(bid, tr.on_bar_closed({k: (int(arr[k][i]) if k == "open_time" else float(arr[k][i]))
                                                        for k in BASE_KEYS}))
                pos = tr.pos
                log.info("%s %s: %d świec 15m%s, kapitał %.2f, pozycja: %s", bid, sym, len(tr.cols["open_time"]),
                         f", nadrobiono {len(arr['open_time']) - cut}" if st else "", tr.equity(),
                         "brak" if not pos else f"{'LONG' if pos['side'] > 0 else 'SHORT'} od {pos['px']:.4f}, "
                                                f"stop {pos['stop']:.4f}")
            await self._refresh_funding(sym)
        self._save()

    # ---------- dane na żywo ----------
    async def _ws_loop(self) -> None:
        # świece futures są tylko pod /market/stream (stary /stream ich nie wysyła); aktualizacje świecy
        # (kilka razy na sekundę, ostatnia cena) służą też do sprawdzania stopów
        streams = "/".join(f"{s.lower()}@kline_15m" for s in self.symbols)
        url = f"{self.ws_url}?streams={streams}"
        backoff = 1
        while True:
            try:
                async with websockets.connect(url, ping_interval=20, ping_timeout=20, close_timeout=5) as ws:
                    log.info("WebSocket futures połączony (%d strumieni)", len(self.symbols))
                    backoff = 1
                    async for raw in ws:
                        msg = json.loads(raw)
                        stream, d = msg.get("stream", ""), msg.get("data") or {}
                        sym = stream.split("@", 1)[0].upper()
                        if sym in self.last_bar and "@kline" in stream:
                            await self._on_kline(sym, d["k"])
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 – każde zerwanie = ponowne połączenie
                log.warning("WebSocket rozłączony: %s – ponawiam za %ss", e, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _on_kline(self, sym: str, k: dict) -> None:
        t = int(k["t"])
        async with self.lock:
            if t > self.last_bar[sym] + STEP and self.forming.get(sym) != t:
                await self._fill_gap(sym, t)
            if t > self.last_bar[sym] and self.forming.get(sym) != t:
                self.forming[sym] = t
                for bid, tr in self._of(sym):
                    self._handle(bid, tr.on_bar_open(t, float(k["o"])))
            if t > self.last_bar[sym]:
                px = float(k["c"])
                for bid, tr in self._of(sym):
                    self._handle(bid, tr.on_price(px, px, now_ms()))
            if k["x"] and t > self.last_bar[sym]:
                bar = {"open_time": t, "open": float(k["o"]), "high": float(k["h"]), "low": float(k["l"]),
                       "close": float(k["c"]), "volume": float(k["v"]), "taker_buy": float(k["V"])}
                fund = await self._funding_in(sym, t)
                for bid, tr in self._of(sym):
                    self._handle(bid, tr.on_bar_closed(bar, fund))
                self.last_bar[sym] = t
                self._save()

    async def _fill_gap(self, sym: str, until: int) -> None:
        arr = await self._fetch(sym, self.last_bar[sym] + STEP)
        n = 0
        for i in range(len(arr["open_time"])):
            t = int(arr["open_time"][i])
            if t >= until:
                break
            bar = {k: (t if k == "open_time" else float(arr[k][i])) for k in BASE_KEYS}
            for bid, tr in self._of(sym):
                self._handle(bid, tr.on_bar_open(t, bar["open"]))
                self._handle(bid, tr.on_bar_closed(bar))
            self.last_bar[sym] = t
            n += 1
        if n:
            log.warning("%s: uzupełniono lukę %d świec 15m (przerwa w połączeniu)", sym, n)

    async def _refresh_funding(self, sym: str) -> None:
        try:
            async with self.session.get(f"{self.rest}/fapi/v1/premiumIndex", params={"symbol": sym}) as r:
                d = await r.json()
            self.funding[sym] = (int(d["nextFundingTime"]), float(d["lastFundingRate"]))
        except Exception as e:  # noqa: BLE001
            log.warning("%s: nie udało się pobrać fundingu: %s", sym, e)

    async def _funding_in(self, sym: str, t: int) -> float:
        nxt, rate = self.funding.get(sym, (0, 0.0))
        if not (t <= nxt < t + STEP):
            return 0.0
        await self._refresh_funding(sym)
        return rate

    # ---------- zdarzenia ----------
    def _handle(self, bot: str, events: list[dict]) -> None:
        for e in events:
            if e["type"] == "funding":
                log.debug("%s %s funding %+.4f USDT", bot, e["symbol"], e["amount"])
                continue
            long_ = e["side"] > 0
            if e["type"] == "open":
                side = Side.BUY if long_ else Side.SELL
                text = (f"{bot} {e['symbol']} OTWARCIE {'LONG' if long_ else 'SHORT'} {e['qty']:.6f} @ {e['price']:.4f}, "
                        f"stop {e['stop']:.4f}, ryzyko {e.get('risk', 0) * 100:.2f}%")
                fill = Fill(e["symbol"], side, e["price"], e["qty"], e["fee"], e["t"], "wejscie")
            else:
                side = Side.SELL if long_ else Side.BUY
                text = (f"{bot} {e['symbol']} ZAMKNIĘCIE {'LONG' if long_ else 'SHORT'} @ {e['price']:.4f} "
                        f"({e['reason']}), wynik {e['pnl']:+.2f} USDT")
                fill = Fill(e["symbol"], side, e["price"], e["qty"], e["fee"], e["t"], e["reason"], e["pnl"])
            log.info("[na niby] %s", text)
            self.storage.record_fill(bot, "paper", fill)
            self.storage.record_event(now_ms(), "trade", e["symbol"], text)
            self.notifier.send(f"[na niby] {text}")

    def _save(self) -> None:
        data = {"saved": now_ms(), "bots": [b for b, _, _ in self.bots],
                "traders": {f"{b}|{s}": tr.to_state() | {"last_bar": tr.last_open_time}
                            for (b, s), tr in self.traders.items()}}
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(self.state_path)

    def status(self) -> str:
        parts = []
        for bid, _, _ in self.bots:
            trs = [tr for (b, _), tr in self.traders.items() if b == bid]
            eq, start = sum(t.equity() for t in trs), sum(t.start_cash for t in trs)
            n, wins = sum(len(t.trades) for t in trs), sum(1 for t in trs for x in t.trades if x[3] > 0)
            openp = sum(1 for t in trs if t.pos)
            parts.append(f"{bid}: {eq:.0f} ({(eq / start - 1) * 100:+.2f}%), {n} trans., wygrane "
                         f"{wins / n * 100 if n else 0:.0f}%, otwarte {openp}")
        return " | ".join(parts)

    async def _periodic(self) -> None:
        last_eq, last_status, day = 0, 0, now_ms() // 86_400_000
        while True:
            await asyncio.sleep(5)
            ts = now_ms()
            blocked = self.stop_file.exists()
            changed = False
            for tr in self.traders.values():
                if tr.block_entries != blocked:
                    tr.block_entries = blocked
                    changed = True
            if changed:
                log.warning("Kill switch %s", "WŁĄCZONY – brak nowych pozycji" if blocked else "wyłączony")
            if ts - last_eq >= 60_000:
                last_eq = ts
                self.storage.record_equity([(f"{b}-{s}", ts, tr.equity()) for (b, s), tr in self.traders.items()])
                self._save()
            if ts - last_status >= 3_600_000:
                last_status = ts
                log.info("%s", self.status())
            if ts // 86_400_000 != day:
                day = ts // 86_400_000
                self.notifier.send("[na niby] raport dzienny: " + self.status())


def run_trend_paper(cfg: dict) -> None:
    runner = TrendRunner(cfg)
    try:
        asyncio.run(runner.run())
    except KeyboardInterrupt:
        runner._save()
        log.info("Zatrzymano (Ctrl+C). Stan zapisany. %s", runner.status())
    finally:
        runner.storage.close()
