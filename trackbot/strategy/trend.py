"""Strategia trendowa (long i short) na wyższych interwałach: wybicie z kanału Donchiana z filtrami.

Wejście (na zamknięciu świecy interwału strategii, wykonanie na otwarciu następnej):
- long:  zamknięcie > najwyższe maksimum z entry_n poprzednich świec, cena > EMA(trend_n),
         efektywność ruchu ER(entry_n) >= er_min, przewaga agresywnych kupujących (flow) >= flow_min
- short: lustrzanie (wybicie dołem, cena < EMA, flow <= 1 - flow_min)
Wyjście: stop początkowy stop_atr*ATR, trailing (najlepsza cena - trail_atr*ATR), wybicie przeciwnego kanału
exit_n, limit czasu max_hold świec.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

import numpy as np

from trackbot.indicators.orderflow import buy_ratio
from trackbot.indicators.ta import atr, ema, rolling_max, rolling_min, rolling_sum, rsi, shift
from trackbot.strategy.genome import Genome

TIMEFRAMES = (15, 60, 240)  # minuty

TREND_SPACE: dict[str, tuple[float, float]] = {
    "tf_idx": (0.0, 2.999),        # 0 = 15m, 1 = 1h, 2 = 4h
    "entry_n": (10, 120),
    "exit_n": (5, 80),
    "trend_n": (20, 400),
    "er_min": (0.0, 0.5),
    "flow_min": (0.40, 0.60),
    "stop_atr": (1.0, 6.0),
    "trail_atr": (1.5, 8.0),
    "max_hold": (12, 600),
    "long_on": (0.0, 1.0),         # > 0.5 = pozycje długie włączone
    "short_on": (0.0, 1.0),        # > 0.5 = pozycje krótkie włączone
}  # risk_per_trade nie ewoluuje: to decyzja o apetycie na ryzyko, nie cecha strategii


@dataclass
class TrendParams(Genome):
    tf_idx: float = 1.5
    entry_n: int = 40
    exit_n: int = 20
    trend_n: int = 200
    er_min: float = 0.1
    flow_min: float = 0.45
    stop_atr: float = 3.0
    trail_atr: float = 4.0
    max_hold: int = 240
    long_on: float = 1.0
    short_on: float = 1.0
    risk_per_trade: float = 0.01

    SPACE: ClassVar[dict[str, tuple[float, float]]] = TREND_SPACE
    INTS: ClassVar[frozenset[str]] = frozenset({"entry_n", "exit_n", "trend_n", "max_hold"})

    @property
    def timeframe(self) -> int:
        return TIMEFRAMES[min(int(self.tf_idx), len(TIMEFRAMES) - 1)]

    @property
    def longs(self) -> bool:
        return self.long_on > 0.5

    @property
    def shorts(self) -> bool:
        return self.short_on > 0.5

    family: ClassVar[str] = "trend"

    def signals(self, ind: "IndicatorCache") -> dict[str, np.ndarray]:
        return trend_signals(self, ind)

    def sides(self) -> str:
        return "+".join(s for s, on in (("long", self.longs), ("short", self.shorts)) if on) or "brak"

    def describe(self) -> str:
        return (f"trend {self.timeframe}m {self.sides()} | wejście {self.entry_n} świec, wyjście {self.exit_n}, "
                f"EMA {self.trend_n}, ER>={self.er_min:.2f}, flow>={self.flow_min:.2f} | stop {self.stop_atr:.1f} ATR, "
                f"trailing {self.trail_atr:.1f} ATR, max {self.max_hold} świec")


class IndicatorCache:
    """Wskaźniki zależą tylko od (interwał, nazwa, długość), więc liczymy je raz na proces."""

    def __init__(self, bars: dict[str, np.ndarray]):
        self.b = bars
        self.memo: dict[tuple, np.ndarray] = {}

    def get(self, name: str, n: int = 0) -> np.ndarray:
        k = (name, n)
        if k not in self.memo:
            self.memo[k] = self._compute(name, n)
        return self.memo[k]

    def _compute(self, name: str, n: int) -> np.ndarray:
        b = self.b
        if name == "hi":            # najwyższe maksimum z n POPRZEDNICH świec
            return shift(rolling_max(b["high"], n), 1)
        if name == "lo":
            return shift(rolling_min(b["low"], n), 1)
        if name == "ema":
            return ema(b["close"], n)
        if name == "atr":
            return atr(b["high"], b["low"], b["close"], n)
        if name == "er":            # efektywność ruchu: |zmiana| / suma |zmian| (1 = idealny trend, 0 = szum)
            c = b["close"]
            path = rolling_sum(np.abs(np.diff(c, prepend=c[0])), n)
            with np.errstate(invalid="ignore", divide="ignore"):
                return np.where(path > 0, np.abs(c - shift(c, n)) / path, 0.0)
        if name == "flow":
            return buy_ratio(b["volume"], b["taker_buy"], n)
        if name == "rsi":
            return rsi(b["close"], n)
        raise KeyError(name)


def trend_signals(p: TrendParams, ind: IndicatorCache) -> dict[str, np.ndarray]:
    """Sygnały na świecach interwału strategii. Indeks k = sygnał znany na ZAMKNIĘCIU świecy k."""
    c = ind.b["close"]
    hi, lo = ind.get("hi", p.entry_n), ind.get("lo", p.entry_n)
    ex_hi, ex_lo = ind.get("hi", p.exit_n), ind.get("lo", p.exit_n)
    trend, er, flow, a = ind.get("ema", p.trend_n), ind.get("er", p.entry_n), ind.get("flow", 3), ind.get("atr", 14)
    ready = np.arange(len(c)) > max(p.entry_n, p.trend_n, p.exit_n, 14)
    ready &= np.isfinite(hi) & np.isfinite(lo) & np.isfinite(a) & (a > 0)
    with np.errstate(invalid="ignore"):
        long_ = ready & (c > hi) & (c > trend) & (er >= p.er_min) & (flow >= p.flow_min) if p.longs \
            else np.zeros(len(c), bool)
        short = ready & (c < lo) & (c < trend) & (er >= p.er_min) & (flow <= 1.0 - p.flow_min) if p.shorts \
            else np.zeros(len(c), bool)
        exit_long = c < ex_lo
        exit_short = c > ex_hi
    return {"long": long_, "short": short, "exit_long": exit_long, "exit_short": exit_short, "atr": a}
