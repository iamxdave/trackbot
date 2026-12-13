"""Silnik czasu rzeczywistego: WebSocket -> cechy -> boty -> zlecenia."""
from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import deque

import aiohttp

from trackbot.agent import Agent
from trackbot.config import DATA_DIR
from trackbot.core.models import BookTop, Candle, Fill, NewsItem, now_ms
from trackbot.data.storage import Storage
from trackbot.exchanges.binance import BinanceFeed
from trackbot.executors import PaperExecutor
from trackbot.features import WARMUP, candles_to_arrays, compute_features, last_row
from trackbot.indicators.orderflow import BurstDetector, book_imbalance
from trackbot.indicators.seasonality import HOUR_MS, streaks
from trackbot.news.hub import NewsHub
from trackbot.notify.telegram import Notifier

log = logging.getLogger("engine")

FEATURES_SHOWN = ("close", "atr", "vol_z", "buy_ratio_5", "cvd_15", "htf_trend", "rsi", "support",
                  "dist_support", "resistance", "breakout", "seasonal")


class SymbolState:
    def __init__(self, symbol: str, cfg: dict):
        m = cfg["market"]
        self.symbol = symbol
        self.candles: deque[Candle] = deque(maxlen=int(m["window_candles"]))
        self.forming: Candle | None = None
        self.book: BookTop | None = None
        self.imbalance: float | None = None
        self.depth_levels = int(m["depth_levels"])
        self.hourly: dict[int, float] = {}
        self.hour_open: dict[int, float] = {}
        self.burst = BurstDetector(m["burst_window_sec"], m["burst_baseline_sec"], m["burst_volume_mult"],
                                   m["burst_min_move_bps"], m["burst_cooldown_sec"])
        self.last_row: dict | None = None
        self.latency_ms: float | None = None
        self.last_burst: dict | None = None

    def add_closed(self, c: Candle) -> bool:
        if self.candles and c.open_time <= self.candles[-1].open_time:
            return False
        self.candles.append(c)
        hk = c.open_time // HOUR_MS
        self.hourly[hk] = c.close / self.hour_open.setdefault(hk, c.open) - 1
        if len(self.hourly) > 24 * 90:
            for k in sorted(self.hourly)[: len(self.hourly) - 24 * 90]:
                self.hourly.pop(k, None)
                self.hour_open.pop(k, None)
        return True

    def features(self, include_forming: bool = False) -> dict | None:
        cs = list(self.candles)
        if include_forming and self.forming and (not cs or self.forming.open_time > cs[-1].open_time):
            cs.append(self.forming)
        if len(cs) < WARMUP + 20:
            return None
        return last_row(compute_features(candles_to_arrays(cs), self.hourly))

    def bid_ask(self) -> tuple[float, float]:
        if self.book:
            return self.book.bid, self.book.ask
        px = self.candles[-1].close if self.candles else 0.0
        return px, px


def _clean(o):
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else o
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


class Engine:
    def __init__(self, cfg: dict, agents: list[Agent], mode: str, controller):
        self.cfg = cfg
        self.mode = mode
        self.agents = agents
        self.controller = controller
        self.symbols: list[str] = cfg["symbols"]
        self.feed = BinanceFeed(cfg)
        self.states = {s: SymbolState(s, cfg) for s in self.symbols}
        self.storage = Storage(DATA_DIR / "trackbot.db")
        self.notifier = Notifier(cfg)
        self.news = NewsHub(cfg, on_item=self._on_news) if cfg["news"]["enabled"] else None
        self.executor = PaperExecutor(self)
        self.events: deque[dict] = deque(maxlen=300)
        self.stop_file = DATA_DIR / "STOP"
        self.kill_switch = False
        self.started = now_ms()
        self.day = self.started // 86_400_000
        self.clock_offset_ms = 0.0
        min_tr = cfg["arena"]["min_trades_for_ranking"]
        self.rank_args = (min_tr, float(cfg["evolution"]["drawdown_penalty"]))

    # ---------- start ----------
    async def run(self) -> None:
        await self.controller.setup(self)
        await self._warmup()
        self.add_event("start", "", f"Start trybu {self.mode}: {len(self.agents)} bot(ów), {', '.join(self.symbols)}")
        tasks = [self.feed.run(self.symbols, self), self.notifier.run(), self._periodic()]
        if self.news:
            tasks.append(self.news.run())
        if self.cfg["dashboard"]["enabled"]:
            from trackbot.dashboard.server import serve_dashboard
            tasks.append(serve_dashboard(self))
        try:
            await asyncio.gather(*tasks)
        finally:
            self.controller.save(self)
            self.storage.close()

    async def _warmup(self) -> None:
        days = int(self.cfg["market"]["hourly_warmup_days"])
        window = int(self.cfg["market"]["window_candles"])
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            await self._sync_clock(s)
            for sym, st in self.states.items():
                for c in await self.feed.fetch_klines(sym, "1h", min(1000, days * 24), session=s):
                    hk = c.open_time // HOUR_MS
                    st.hour_open[hk] = c.open
                    if c.closed:
                        st.hourly[hk] = c.close / c.open - 1
                for c in await self.feed.fetch_klines(sym, "1m", min(1000, window), session=s):
                    if c.closed:
                        st.add_closed(c)
                st.last_row = st.features()
                log.info("%s: rozgrzewka %d świec 1m, %d godzin historii", sym, len(st.candles), len(st.hourly))

    async def _sync_clock(self, session: aiohttp.ClientSession) -> None:
        try:
            self.clock_offset_ms, rtt = await self.feed.server_time_offset(session)
        except Exception as e:  # noqa: BLE001
            log.warning("Nie udało się zmierzyć zegara giełdy: %s", e)
            return
        log.info("Zegar: lokalny - Binance = %+.0f ms, RTT %.0f ms", self.clock_offset_ms, rtt)
        if abs(self.clock_offset_ms) > 500:
            log.warning("Zegar systemu odbiega o %.0f ms – włącz synchronizację czasu (NTP). "
                        "Bot to kompensuje, ale zlecenia live mogą być odrzucane.", self.clock_offset_ms)

    # ---------- zdarzenia z WebSocketa ----------
    async def on_connected(self) -> None:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            for sym, st in self.states.items():
                try:
                    for c in await self.feed.fetch_klines(sym, "1m", 100, session=s):
                        if c.closed:
                            st.add_closed(c)
                except Exception as e:  # noqa: BLE001
                    log.warning("Uzupełnianie luki %s: %s", sym, e)

    async def on_kline(self, symbol: str, candle: Candle) -> None:
        st = self.states.get(symbol)
        if st is None:
            return
        if candle.closed:
            st.forming = None
            if st.add_closed(candle):
                await self._evaluate(symbol, final=True)
        else:
            st.forming = candle

    async def on_book(self, symbol: str, book: BookTop) -> None:
        st = self.states.get(symbol)
        if st is None:
            return
        st.book = book
        for agent in self.agents:
            for intent in agent.on_tick(symbol, book.bid, book.ask, book.ts):
                self.executor.submit(agent, intent, book.bid, book.ask, book.ts)

    async def on_depth(self, symbol: str, bids, asks) -> None:
        st = self.states.get(symbol)
        if st is not None:
            st.imbalance = book_imbalance(bids, asks, st.depth_levels)

    async def on_trade(self, symbol: str, price: float, qty: float, buyer_maker: bool, trade_ts: int, event_ts: int) -> None:
        st = self.states.get(symbol)
        if st is None:
            return
        lat = now_ms() - self.clock_offset_ms - event_ts
        st.latency_ms = lat if st.latency_ms is None else st.latency_ms * 0.98 + lat * 0.02
        ev = st.burst.update(trade_ts, price, qty, not buyer_maker)
        if ev:
            await self._on_burst(symbol, ev)

    # ---------- logika ----------
    async def _evaluate(self, symbol: str, final: bool) -> None:
        st = self.states[symbol]
        f = st.features(include_forming=not final)
        if f is None:
            return
        if final:
            st.last_row = f
        bid, ask = st.bid_ask()
        if bid <= 0:
            return
        ts = now_ms()
        news = self.news.score(symbol, ts) if self.news else None
        for agent in self.agents:
            for intent in agent.on_candle(symbol, f, ts, bid, ask, news=news, book=st.imbalance, final=final):
                self.executor.submit(agent, intent, bid, ask, ts)

    async def _on_burst(self, symbol: str, ev: dict) -> None:
        st = self.states[symbol]
        st.last_burst = ev
        who = "kupujących" if ev["delta"] > 0 else "sprzedających"
        text = (f"Gwałtowny ruch {'w górę' if ev['direction'] == 'up' else 'w dół'} {ev['move_bps']:+.1f} bps, "
                f"wolumen x{ev['volume_mult']:.1f}, przewaga {who} {abs(ev['delta']) * 100:.0f}%")
        self.add_event("burst", symbol, text, notify=True)
        if self.news:
            asyncio.get_running_loop().create_task(self._explain(symbol))
        await self._evaluate(symbol, final=False)

    async def _explain(self, symbol: str) -> None:
        await self.news.check_now()
        items = self.news.recent(symbol, minutes=120, limit=3)
        if items:
            text = "Możliwa przyczyna: " + " | ".join(f"[{i.source}] {i.title} ({i.sentiment:+.1f})" for i in items)
        else:
            text = "Brak świeżych newsów – ruch prawdopodobnie z order flow (duży gracz, likwidacje, stop-lossy)."
        self.add_event("explain", symbol, text, notify=True)

    def _on_news(self, item: NewsItem) -> None:
        strength = abs(item.sentiment) * item.impact
        if strength < float(self.cfg["news"]["strong_threshold"]):
            return
        targets = item.assets or (self.symbols if item.market else [])
        if not targets:
            return
        self.add_event("news", ",".join(targets), f"[{item.source}] {item.title} (wydźwięk {item.sentiment:+.2f})",
                       notify=True)
        loop = asyncio.get_running_loop()
        for sym in targets:
            if sym in self.states:
                loop.create_task(self._evaluate(sym, final=False))

    def on_fill(self, agent: Agent, fill: Fill, mode: str, latency_ms: float | None = None) -> None:
        self.storage.record_fill(agent.id, mode, fill)
        text = f"{agent.id} {fill.side.value} {fill.qty:.6f} @ {fill.price:.4f} ({fill.reason})"
        if fill.side.value == "SELL":
            text += f" PnL {fill.pnl:+.2f}"
        if latency_ms is not None:
            text += f" [{latency_ms:.0f} ms]"
        notify = mode == "live" or bool(self.cfg["arena"]["notify_paper_trades"])
        self.add_event("trade", fill.symbol, text, notify=notify)

    def add_event(self, kind: str, symbol: str, text: str, notify: bool = False) -> None:
        ts = now_ms()
        self.events.append({"ts": ts, "kind": kind, "symbol": symbol, "text": text})
        self.storage.record_event(ts, kind, symbol, text)
        log.info("[%s] %s %s", kind, symbol, text)
        if notify:
            self.notifier.send(f"{symbol} {text}".strip())

    # ---------- zadania okresowe ----------
    async def _periodic(self) -> None:
        last_snapshot = 0
        last_clock = now_ms()
        while True:
            await asyncio.sleep(5)
            ts = now_ms()
            if ts - last_clock >= 600_000:
                last_clock = ts
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
                    await self._sync_clock(s)
            active = self.stop_file.exists()
            if active != self.kill_switch:
                self.kill_switch = active
                self.add_event("kill_switch", "", "KILL SWITCH WŁĄCZONY – brak nowych pozycji" if active
                               else "Kill switch wyłączony", notify=True)
            for a in self.agents:
                a.risk.kill_switch = active
                a.update_drawdown()
            if ts - last_snapshot >= 60_000:
                last_snapshot = ts
                self.storage.record_equity([(a.id, ts, a.equity()) for a in self.agents])
                self.controller.save(self)
            try:
                await self.controller.tick(self)
            except Exception:  # noqa: BLE001
                log.exception("Błąd w zadaniu okresowym")
            day = ts // 86_400_000
            if day != self.day:
                self.day = day
                self.daily_report()

    def leaderboard(self) -> list[Agent]:
        return sorted(self.agents, key=lambda a: a.fitness(*self.rank_args), reverse=True)

    def daily_report(self) -> None:
        lines = [f"Raport dzienny trackbot ({self.mode})", ""]
        for i, a in enumerate(self.leaderboard(), 1):
            m = a.metrics()
            lines.append(f"{i}. {a.id} ryzyko {m['risk_per_trade_pct']:.1f}% | zwrot {m['return_pct']:+.2f}% | "
                         f"DD {m['max_dd_pct']:.1f}% | transakcje {m['trades']} | win {m['win_rate']:.0f}%")
        lines.append("")
        for sym, st in self.states.items():
            for s in streaks(st.hourly)[:3]:
                lines.append(f"{sym}: {s['hour']:02d}:00 UTC – {s['days']} dni z rzędu {s['direction']} "
                             f"(śr. {s['avg_pct']:+.2f}%)")
        text = "\n".join(lines)
        (DATA_DIR / "reports" / f"daily_{time.strftime('%Y-%m-%d')}.md").write_text(text, encoding="utf-8")
        self.notifier.send(text)
        log.info("\n%s", text)

    def snapshot(self) -> dict:
        ts = now_ms()
        symbols = {}
        for sym, st in self.states.items():
            bid, ask = st.bid_ask()
            row = st.last_row or {}
            symbols[sym] = {
                "bid": bid, "ask": ask, "spread_bps": st.book.spread_bps if st.book else None,
                "imbalance": st.imbalance, "latency_ms": st.latency_ms,
                "news_score": self.news.score(sym, ts) if self.news else None,
                "features": {k: row.get(k) for k in FEATURES_SHOWN},
                "last_burst": st.last_burst,
                "streaks": streaks(st.hourly)[:3],
            }
        news = []
        if self.news:
            news = [{"ts": i.ts, "source": i.source, "title": i.title, "url": i.url, "sentiment": i.sentiment,
                     "assets": i.assets} for i in self.news.recent(None, minutes=360, limit=15)]
        return _clean({
            "mode": self.mode, "now": ts, "started": self.started, "kill_switch": self.kill_switch,
            "generation": getattr(self.controller, "generation", 0),
            "fear_greed": self.news.fear_greed if self.news else None,
            "symbols": symbols,
            "agents": [a.metrics(ts, *self.rank_args) for a in self.leaderboard()],
            "events": list(self.events)[-60:][::-1],
            "news": news,
        })
