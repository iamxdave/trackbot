"""Strategia powrotu do średniej w trendzie (wysoki % wygranych): kupuj korekty w trendzie wzrostowym,
sprzedawaj (short) odbicia w trendzie spadkowym, wychodź, gdy cena wróci do średniej.

Wejście long na zamknięciu świecy (wykonanie na otwarciu następnej):
  cena > EMA(trend_n) (trend wzrostowy), RSI(rsi_n) <= rsi_low (wyprzedanie),
  cena co najmniej dev_atr * ATR poniżej EMA(mean_n) (rozciągnięcie od średniej)
Wyjście long: cena >= EMA(mean_n) albo RSI >= rsi_exit; stop stop_atr * ATR; trailing trail_atr * ATR; limit czasu.
Short lustrzanie. Typowo: dużo małych wygranych, rzadsze większe straty – dlatego stop i limit czasu są kluczowe.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

import numpy as np

from trackbot.strategy.genome import Genome
from trackbot.strategy.trend import TIMEFRAMES, IndicatorCache

REVERT_SPACE: dict[str, tuple[float, float]] = {
    "tf_idx": (0.0, 2.999),
    "trend_n": (20, 400),
    "mean_n": (5, 60),
    "rsi_n": (2, 14),
    "rsi_low": (5.0, 40.0),
    "rsi_exit": (50.0, 90.0),
    "dev_atr": (0.0, 3.0),
    "stop_atr": (1.0, 8.0),
    "trail_atr": (2.0, 20.0),
    "max_hold": (3, 120),
    "long_on": (0.0, 1.0),
    "short_on": (0.0, 1.0),
}


@dataclass
class RevertParams(Genome):
    tf_idx: float = 1.5
    trend_n: int = 200
    mean_n: int = 20
    rsi_n: int = 3
    rsi_low: float = 15.0
    rsi_exit: float = 65.0
    dev_atr: float = 1.0
    stop_atr: float = 3.0
    trail_atr: float = 10.0
    max_hold: int = 24
    long_on: float = 1.0
    short_on: float = 1.0
    risk_per_trade: float = 0.01

    SPACE: ClassVar[dict[str, tuple[float, float]]] = REVERT_SPACE
    INTS: ClassVar[frozenset[str]] = frozenset({"trend_n", "mean_n", "rsi_n", "max_hold"})
    family: ClassVar[str] = "revert"

    @property
    def timeframe(self) -> int:
        return TIMEFRAMES[min(int(self.tf_idx), len(TIMEFRAMES) - 1)]

    @property
    def longs(self) -> bool:
        return self.long_on > 0.5

    @property
    def shorts(self) -> bool:
        return self.short_on > 0.5

    def sides(self) -> str:
        return "+".join(s for s, on in (("long", self.longs), ("short", self.shorts)) if on) or "brak"

    def signals(self, ind: IndicatorCache) -> dict[str, np.ndarray]:
        return revert_signals(self, ind)

    def describe(self) -> str:
        return (f"revert {self.timeframe}m {self.sides()} | trend EMA {self.trend_n}, średnia EMA {self.mean_n}, "
                f"RSI{self.rsi_n}<={self.rsi_low:.0f} (wyjście {self.rsi_exit:.0f}), odchylenie>={self.dev_atr:.1f} ATR | "
                f"stop {self.stop_atr:.1f} ATR, trailing {self.trail_atr:.1f} ATR, max {self.max_hold} świec")


def revert_signals(p: RevertParams, ind: IndicatorCache) -> dict[str, np.ndarray]:
    c = ind.b["close"]
    trend, mean, r, a = ind.get("ema", p.trend_n), ind.get("ema", p.mean_n), ind.get("rsi", p.rsi_n), ind.get("atr", 14)
    n = len(c)
    ready = (np.arange(n) > max(p.trend_n, p.mean_n, 14)) & np.isfinite(a) & (a > 0)
    with np.errstate(invalid="ignore", divide="ignore"):
        stretch = (mean - c) / a          # > 0: cena poniżej średniej
        long_ = (ready & (c > trend) & (r <= p.rsi_low) & (stretch >= p.dev_atr)) if p.longs else np.zeros(n, bool)
        short = (ready & (c < trend) & (r >= 100 - p.rsi_low) & (-stretch >= p.dev_atr)) if p.shorts \
            else np.zeros(n, bool)
        exit_long = (c >= mean) | (r >= p.rsi_exit)
        exit_short = (c <= mean) | (r <= 100 - p.rsi_exit)
    return {"long": long_, "short": short, "exit_long": exit_long, "exit_short": exit_short, "atr": a}
