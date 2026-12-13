"""Strategia trendowa w wersji zdarzeniowej (na żywo). Logika 1:1 z trackbot.bars.run_trend – test
tests/test_trend_trader.py odtwarza historię świeca po świecy i wymaga identycznych transakcji.

Zdarzenia:
- on_bar_open(t, o):   otwarcie nowej świecy 15m; jeśli właśnie zamknęła się świeca interwału strategii,
                       zapada decyzja (trailing, wyjście, wejście) wykonywana po cenie otwarcia
- on_bar_closed(bar):  zamknięta świeca 15m: stop wewnątrz świecy, funding, najlepsza cena, dopisanie do historii
- on_price(bid, ask):  tylko na żywo – stop sprawdzany na bieżących cenach, bez czekania na koniec świecy
"""
from __future__ import annotations

import math

import numpy as np

from trackbot.bars import BarCosts, resample
from trackbot.sizing import Sizer, Sizing
from trackbot.strategy.trend import IndicatorCache

BASE_KEYS = ("open_time", "open", "high", "low", "close", "volume", "taker_buy")


class TrendTrader:
    def __init__(self, symbol: str, p, costs: BarCosts, cash: float, max_leverage: float = 1.0,
                 sizing: Sizing | None = None):
        self.symbol = symbol
        self.p = p
        self.costs = costs
        self.sizer = Sizer(sizing or Sizing(risk=p.risk_per_trade, max_leverage=max_leverage))
        self.max_leverage = self.sizer.c.max_leverage
        self.tf_ms = p.timeframe * 60_000
        self.start_cash = self.cash = self.peak = cash
        self.max_dd = 0.0
        self.cols: dict[str, list] = {k: [] for k in BASE_KEYS}
        self.pos: dict | None = None
        self.trades: list[tuple] = []
        self.block_entries = False
        self.last_decision: dict = {}

    # ---------- historia ----------
    def add_history(self, arrays: dict) -> None:
        for k in BASE_KEYS:
            self.cols[k].extend(np.asarray(arrays[k]).tolist())

    @property
    def last_open_time(self) -> int:
        return int(self.cols["open_time"][-1]) if self.cols["open_time"] else -1

    def _signals(self) -> tuple[dict, int, np.ndarray]:
        base = {k: np.asarray(v, dtype=np.int64 if k == "open_time" else float) for k, v in self.cols.items()}
        bars, _ = resample(base, self.p.timeframe)
        return self.p.signals(IndicatorCache(bars)), len(bars["close"]) - 1, bars["open_time"]

    # ---------- wycena ----------
    def equity(self, price: float | None = None) -> float:
        if not self.pos:
            return self.cash
        px = price if price is not None else self.cols["close"][-1]
        return self.cash + self.pos["side"] * self.pos["qty"] * (px - self.pos["px"])

    def _mark(self, eq: float) -> None:
        if eq > self.peak:
            self.peak = eq
        elif self.peak > 0:
            self.max_dd = max(self.max_dd, 1 - eq / self.peak)

    # ---------- zdarzenia ----------
    def on_bar_open(self, t: int, o: float) -> list[dict]:
        last = self.last_open_time
        if last < 0 or t <= last or t // self.tf_ms == last // self.tf_ms:
            return []
        sig, m, bar_t = self._signals()
        a = float(sig["atr"][m])
        self.last_decision = {"t": t, "long": bool(sig["long"][m]), "short": bool(sig["short"][m]),
                              "exit_long": bool(sig["exit_long"][m]), "exit_short": bool(sig["exit_short"][m]),
                              "atr": a}
        ev = []
        pos = self.pos
        k = int(np.searchsorted(bar_t, pos["k_t"])) if pos else -1  # świeca wejścia (po czasie – odporne na restart)
        if pos and m > k:
            s = pos["side"]
            if a == a:
                trail = pos["best"] - s * self.p.trail_atr * a
                pos["stop"] = max(pos["stop"], trail) if s > 0 else min(pos["stop"], trail)
            reason = "sygnal" if (sig["exit_long"][m] if s > 0 else sig["exit_short"][m]) else (
                "limit_czasu" if m - k >= self.p.max_hold else None)
            if reason:
                ev.append(self._close(t, o * (1 - s * self.costs.per_side), reason))
        if self.pos is None and not self.block_entries and (sig["long"][m] or sig["short"][m]):
            e = self._open(t, o, 1 if sig["long"][m] else -1, int(bar_t[m]), a)
            if e:
                ev.append(e)
        return ev

    def on_bar_closed(self, bar: dict, fund: float = 0.0) -> list[dict]:
        ev = []
        pos = self.pos
        if pos:
            s = pos["side"]
            if s > 0 and bar["low"] <= pos["stop"]:
                ev.append(self._close(bar["open_time"], min(pos["stop"], bar["open"]) * (1 - self.costs.per_side), "stop"))
            elif s < 0 and bar["high"] >= pos["stop"]:
                ev.append(self._close(bar["open_time"], max(pos["stop"], bar["open"]) * (1 + self.costs.per_side), "stop"))
            else:
                pos["best"] = max(pos["best"], bar["high"]) if s > 0 else min(pos["best"], bar["low"])
                if fund:
                    amt = s * pos["qty"] * bar["open"] * fund
                    self.cash -= amt
                    pos["fund"] -= amt
                    ev.append({"type": "funding", "symbol": self.symbol, "amount": -amt, "rate": fund})
                eq = self.cash + s * pos["qty"] * (bar["close"] - pos["px"])
                if eq <= 0:  # przy dźwigni: likwidacja, strata ograniczona do kapitału
                    ev.append(self._close(bar["open_time"], bar["close"] * (1 - s * self.costs.per_side), "likwidacja"))
                    self.cash = 0.0
                    self.max_dd = 1.0
                else:
                    self._mark(eq)
        for k in BASE_KEYS:
            self.cols[k].append(bar[k])
        return ev

    def on_price(self, bid: float, ask: float, ts: int) -> list[dict]:
        pos = self.pos
        if not pos:
            return []
        slip = self.costs.per_side
        if pos["side"] > 0 and bid <= pos["stop"]:
            return [self._close(ts, bid * (1 - slip), "stop")]
        if pos["side"] < 0 and ask >= pos["stop"]:
            return [self._close(ts, ask * (1 + slip), "stop")]
        return []

    def force_close(self, ts: int, price: float, reason: str) -> list[dict]:
        if not self.pos:
            return []
        return [self._close(ts, price * (1 - self.pos["side"] * self.costs.per_side), reason)]

    # ---------- wykonanie (na niby) ----------
    def _open(self, t: int, o: float, s: int, k_t: int, a: float) -> dict | None:
        px = o * (1 + s * self.costs.per_side)
        dist = self.p.stop_atr * a
        eq0 = self.cash
        if eq0 <= 0:
            return None
        r = self.sizer.risk(eq0)
        qty = min(eq0 * r / dist, eq0 * self.max_leverage / px) if dist > 0 and a == a else 0.0
        if qty <= 0 or not math.isfinite(qty):
            return None
        fee_in = px * qty * self.costs.fee_rate
        self.cash -= fee_in
        self.pos = {"side": s, "qty": qty, "px": px, "k_t": k_t, "t": t, "stop": px - s * dist, "best": px,
                    "fund": 0.0, "fee_in": fee_in, "eq0": eq0, "risk_amt": qty * dist}
        return {"type": "open", "symbol": self.symbol, "side": s, "price": px, "qty": qty, "fee": fee_in,
                "stop": px - s * dist, "t": t, "risk": r}

    def _close(self, t: int, px: float, reason: str) -> dict:
        pos = self.pos
        s, qty = pos["side"], pos["qty"]
        fee_out = px * qty * self.costs.fee_rate
        self.cash += s * qty * (px - pos["px"]) - fee_out
        pnl = s * qty * (px - pos["px"]) - fee_out - pos["fee_in"] + pos["fund"]
        self.trades.append((pos["t"], t, s, pnl, pnl / pos["eq0"], reason, pos.get("risk_amt", 0.0), qty * pos["px"]))
        self.sizer.on_close(pnl, pos.get("risk_amt", 0.0))
        self.trades = self.trades[-500:]
        self._mark(self.cash)
        self.pos = None
        return {"type": "close", "symbol": self.symbol, "side": s, "price": px, "qty": qty, "fee": fee_out,
                "pnl": pnl, "reason": reason, "t": t}

    # ---------- stan ----------
    def to_state(self) -> dict:
        return {"symbol": self.symbol, "family": self.p.family, "params": self.p.to_dict(), "sizing": self.sizer.c.to_dict(),
                "sizer": self.sizer.to_state(), "start_cash": self.start_cash, "cash": self.cash,
                "peak": self.peak, "max_dd": self.max_dd, "pos": self.pos, "trades": self.trades[-200:]}

    def load_state(self, st: dict) -> None:
        self.start_cash, self.cash = st["start_cash"], st["cash"]
        self.peak, self.max_dd = st.get("peak", self.cash), st.get("max_dd", 0.0)
        self.pos = st.get("pos")
        self.trades = [tuple(t) for t in st.get("trades", [])]
        self.sizer.load_state(st.get("sizer", {}))
