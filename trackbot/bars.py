"""Backtest strategii trendowej na Å›wiecach 15m kontraktÃ³w futures: long i short, funding, stopy wewnÄ…trz Å›wiecy.

Zasady (bez patrzenia w przyszÅ‚oÅ›Ä‡):
- sygnaÅ‚ liczony na zamkniÄ™ciu Å›wiecy interwaÅ‚u strategii (15m/1h/4h), wykonanie na otwarciu nastÄ™pnej Å›wiecy 15m
- stop sprawdzany na kaÅ¼dej Å›wiecy 15m; przy luce cenowej wykonanie po gorszej cenie otwarcia
- trailing stop przesuwany tylko na zamkniÄ™ciach Å›wiec strategii, na podstawie Å›wiec juÅ¼ zamkniÄ™tych
- funding naliczany, gdy pozycja jest otwarta w chwili rozliczenia (long pÅ‚aci dodatni funding, short dostaje)
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass

import numpy as np

from trackbot.data.history import load_funding, load_history
from trackbot.sizing import Sizer, Sizing
from trackbot.strategy.trend import IndicatorCache

DAY_MS = 86_400_000


@dataclass(frozen=True)
class BarCosts:
    fee_rate: float = 0.0005      # taker futures za stronÄ™
    slippage_bps: float = 3.0
    half_spread_bps: float = 0.5

    @property
    def per_side(self) -> float:
        return (self.slippage_bps + self.half_spread_bps) / 1e4

    def scaled(self, k: float) -> "BarCosts":
        return BarCosts(self.fee_rate * k, self.slippage_bps * k, self.half_spread_bps * k)


class _LRU(IndicatorCache):
    def __init__(self, bars: dict[str, np.ndarray], cap: int = 48):
        super().__init__(bars)
        self.memo = OrderedDict()
        self.cap = cap

    def get(self, name: str, n: int = 0) -> np.ndarray:
        k = (name, n)
        if k in self.memo:
            self.memo.move_to_end(k)
            return self.memo[k]
        v = self._compute(name, n)
        self.memo[k] = v
        if len(self.memo) > self.cap:
            self.memo.popitem(last=False)
        return v


@dataclass
class Timeframe:
    bars: dict[str, np.ndarray]
    dec: np.ndarray          # dec[k] = indeks Å›wiecy 15m, na ktÃ³rej otwarciu wykonujemy sygnaÅ‚ ze Å›wiecy k
    dob: list[int]           # dob[i] = k, jeÅ›li na otwarciu Å›wiecy 15m i wÅ‚aÅ›nie zamknÄ™Å‚a siÄ™ Å›wieca k, inaczej -1
    ind: IndicatorCache


def resample(base: dict[str, np.ndarray], tf_min: int) -> tuple[dict[str, np.ndarray], np.ndarray]:
    """Åšwiece 15m -> Å›wiece interwaÅ‚u tf_min. Zwraca (Å›wiece, indeksy poczÄ…tkÃ³w grup w danych 15m)."""
    t, n = base["open_time"], len(base["open_time"])
    g = t // (tf_min * 60_000)
    starts = np.flatnonzero(np.r_[True, g[1:] != g[:-1]])
    ends = np.r_[starts[1:], n] - 1
    bars = {
        "open_time": g[starts] * tf_min * 60_000,
        "open": base["open"][starts], "close": base["close"][ends],
        "high": np.maximum.reduceat(base["high"], starts), "low": np.minimum.reduceat(base["low"], starts),
        "volume": np.add.reduceat(base["volume"], starts), "taker_buy": np.add.reduceat(base["taker_buy"], starts),
    }
    return bars, starts


class SymbolBars:
    def __init__(self, symbol: str, base: dict[str, np.ndarray], fund_t: np.ndarray, fund_r: np.ndarray):
        self.symbol = symbol
        self.base = base
        t = base["open_time"]
        self.t = t
        self.n = len(t)
        self.step = int(np.median(np.diff(t[:1000]))) if self.n > 1 else 900_000
        self.o, self.h = base["open"].tolist(), base["high"].tolist()
        self.l, self.c = base["low"].tolist(), base["close"].tolist()
        self.tl = t.tolist()
        fund = np.zeros(self.n)
        if len(fund_t):
            j = np.searchsorted(t, fund_t, side="right") - 1
            ok = (j >= 0) & (fund_t < t[np.clip(j, 0, None)] + self.step)
            np.add.at(fund, j[ok], fund_r[ok])
        self.fund = fund.tolist()
        day = t // DAY_MS
        self.day_start = (np.diff(day, prepend=day[0] - 1) != 0).tolist() if self.n else []
        self._tf: dict[int, Timeframe] = {}

    @classmethod
    def load(cls, symbol: str, interval: str = "15m", market: str = "um") -> "SymbolBars":
        ft, fr = load_funding(symbol) if market == "um" else (np.array([], np.int64), np.array([]))
        return cls(symbol, load_history(symbol, interval, market), ft, fr)

    def index(self, ts_ms: int) -> int:
        return int(np.searchsorted(self.t, ts_ms, side="left"))

    def timeframe(self, tf_min: int) -> Timeframe:
        if tf_min in self._tf:
            return self._tf[tf_min]
        n = self.n
        bars, starts = resample(self.base, tf_min)
        dec = np.r_[starts[1:], n]
        dob = np.full(n, -1, dtype=np.int64)
        dob[starts[1:]] = np.arange(len(starts) - 1)
        tf = Timeframe(bars, dec, dob.tolist(), _LRU(bars))
        self._tf[tf_min] = tf
        return tf


def run_trend(sb: SymbolBars, p, i0: int, i1: int, costs: BarCosts,
              start_cash: float = 10_000.0, max_leverage: float = 1.0, sizing: Sizing | None = None) -> dict:
    """Backtest dowolnej strategii z metodÄ… signals(ind) (trend, revert). sizing=None: staÅ‚e p.risk_per_trade."""
    sizer = Sizer(sizing or Sizing(risk=p.risk_per_trade, max_leverage=max_leverage))
    lev = sizer.c.max_leverage
    tf = sb.timeframe(p.timeframe)
    sig = p.signals(tf.ind)
    i0, i1 = max(i0, 0), min(i1, sb.n)
    cand_k = np.flatnonzero(sig["long"] | sig["short"])
    cand_i = tf.dec[cand_k]
    keep = (cand_i >= i0) & (cand_i < i1)
    cand_k, cand_i = cand_k[keep].tolist(), cand_i[keep].tolist()
    is_long = sig["long"]
    exl, exs, atr_l = sig["exit_long"].tolist(), sig["exit_short"].tolist(), sig["atr"].tolist()
    o, h, l, c, t, fund, dstart, dob = sb.o, sb.h, sb.l, sb.c, sb.tl, sb.fund, sb.day_start, tf.dob
    fee, cost = costs.fee_rate, costs.per_side

    cash = peak = start_cash
    max_dd = 0.0
    trades: list[tuple] = []
    marks: list[tuple[int, float]] = [(t[i0], cash)] if i0 < sb.n else []
    side, qty, entry_px, entry_k, entry_t, stop, best, fund_acc, fee_in, eq0 = 0, 0.0, 0.0, -1, 0, 0.0, 0.0, 0.0, 0.0, 0.0
    risk_amt = 0.0
    ci, ncand = 0, len(cand_i)

    def close(i: int, px: float, reason: str) -> None:
        nonlocal cash, peak, max_dd, side
        fee_out = px * qty * fee
        cash += side * qty * (px - entry_px) - fee_out
        pnl = side * qty * (px - entry_px) - fee_out - fee_in + fund_acc
        trades.append((entry_t, t[i], side, pnl, pnl / eq0, reason, risk_amt, qty * entry_px))
        sizer.on_close(pnl, risk_amt)
        if cash > peak:
            peak = cash
        elif peak > 0:
            max_dd = max(max_dd, min(1.0, 1 - cash / peak))
        marks.append((t[i], cash))
        side = 0

    i = i0
    while i < i1:
        if side == 0:
            while ci < ncand and cand_i[ci] < i:
                ci += 1
            if ci >= ncand or cash <= 0:
                break
            i, k = cand_i[ci], cand_k[ci]
            ci += 1
            s = 1 if is_long[k] else -1
            px = o[i] * (1 + s * cost)
            dist = p.stop_atr * atr_l[k]
            eq0 = cash
            r = sizer.risk(eq0)
            qty = min(eq0 * r / dist, eq0 * lev / px) if dist > 0 else 0.0
            if qty <= 0:
                continue
            risk_amt = qty * dist
            fee_in = px * qty * fee
            cash -= fee_in
            side, entry_px, entry_k, entry_t = s, px, k, t[i]
            stop, best, fund_acc = px - s * dist, px, 0.0
        else:
            m = dob[i]
            if m > entry_k:
                a = atr_l[m]
                if a == a:
                    trail = best - side * p.trail_atr * a
                    stop = max(stop, trail) if side > 0 else min(stop, trail)
                reason = "sygnal" if (exl[m] if side > 0 else exs[m]) else (
                    "limit_czasu" if m - entry_k >= p.max_hold else None)
                if reason:
                    close(i, o[i] * (1 - side * cost), reason)
                    continue  # na tej samej Å›wiecy moÅ¼e od razu wejÅ›Ä‡ w przeciwnÄ… stronÄ™
        if side > 0:
            if l[i] <= stop:
                close(i, min(stop, o[i]) * (1 - cost), "stop")
                i += 1
                continue
            if h[i] > best:
                best = h[i]
        else:
            if h[i] >= stop:
                close(i, max(stop, o[i]) * (1 + cost), "stop")
                i += 1
                continue
            if l[i] < best:
                best = l[i]
        f = fund[i]
        if f:
            amt = side * qty * o[i] * f
            cash -= amt
            fund_acc -= amt
        eq = cash + side * qty * (c[i] - entry_px)
        if eq <= 0:  # przy dÅºwigni: likwidacja, strata ograniczona do kapitaÅ‚u
            close(i, c[i] * (1 - side * cost), "likwidacja")
            cash = 0.0
            marks.append((t[i], 0.0))
            max_dd = 1.0
            break
        if eq > peak:
            peak = eq
        elif peak > 0 and 1 - eq / peak > max_dd:
            max_dd = min(1.0, 1 - eq / peak)
        if dstart[i]:
            marks.append((t[i], eq))
        i += 1
    if side != 0:
        last = i1 - 1
        close(last, c[last] * (1 - side * cost), "koniec_okresu")

    wins = sum(1 for tr in trades if tr[3] > 0)
    gp = sum(tr[3] for tr in trades if tr[3] > 0)
    gl = -sum(tr[3] for tr in trades if tr[3] <= 0)
    return {
        "symbol": sb.symbol, "return": max(cash / start_cash - 1, -1.0), "max_dd": max_dd, "trades": len(trades),
        "wins": wins, "gross_profit": gp, "gross_loss": gl, "trade_list": trades, "marks": marks,
        "longs": sum(1 for tr in trades if tr[2] > 0), "shorts": sum(1 for tr in trades if tr[2] < 0),
    }


def daily_equity(marks: list[tuple[int, float]], days: np.ndarray) -> np.ndarray:
    """KapitaÅ‚ na poczÄ…tek kaÅ¼dego dnia (wartoÅ›Ä‡ ostatniego znanego punktu)."""
    if not marks:
        return np.ones(len(days))
    mt = np.array([m[0] for m in marks], dtype=np.int64)
    mv = np.array([m[1] for m in marks])
    idx = np.searchsorted(mt, days, side="right") - 1
    return np.where(idx >= 0, mv[np.clip(idx, 0, None)], mv[0])


def buy_and_hold(sb: SymbolBars, i0: int, i1: int) -> float:
    i1 = min(i1, sb.n)
    return sb.c[i1 - 1] / sb.o[i0] - 1 if i1 > i0 else 0.0
