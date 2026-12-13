"""Wielkość pozycji: ile procent kapitału ryzykować w transakcji (ryzyko = strata, gdy zadziała stop).

Tryby:
- fixed: stałe ryzyko `risk`
- kelly: uczy się z ostatnich `window` transakcji: f = kelly_frac * E[R] / E[R^2] (R = wynik w jednostkach ryzyka),
         przycięte do [risk_min, risk_max]; do zebrania `min_trades` transakcji używa `risk`
- dd:    pełne ryzyko risk_max na szczycie kapitału, liniowo mniej w obsunięciu, risk_min przy obsunięciu `dd_max`
Dźwignia: pozycja nigdy nie przekracza max_leverage x kapitał.
"""
from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class Sizing:
    mode: str = "fixed"
    risk: float = 0.01
    risk_min: float = 0.0025
    risk_max: float = 0.05
    kelly_frac: float = 0.5
    window: int = 30
    min_trades: int = 10
    dd_max: float = 0.3
    max_leverage: float = 1.0

    def label(self) -> str:
        if self.mode == "kelly":
            return (f"Kelly x{self.kelly_frac:g} ({self.risk_min * 100:g}–{self.risk_max * 100:g}%, start "
                    f"{self.risk * 100:g}%), dźwignia max {self.max_leverage:g}x")
        if self.mode == "dd":
            return (f"wg obsunięcia {self.risk_max * 100:g}% → {self.risk_min * 100:g}% przy DD {self.dd_max * 100:g}%, "
                    f"dźwignia max {self.max_leverage:g}x")
        return f"stałe {self.risk * 100:g}%, dźwignia max {self.max_leverage:g}x"

    def to_dict(self) -> dict:
        return asdict(self)


class Sizer:
    def __init__(self, cfg: Sizing):
        self.c = cfg
        self.R: deque[float] = deque(maxlen=cfg.window)
        self.peak = 0.0

    def risk(self, equity: float) -> float:
        c = self.c
        if c.mode == "kelly":
            if len(self.R) < c.min_trades:
                return c.risk
            m = sum(self.R) / len(self.R)
            m2 = sum(r * r for r in self.R) / len(self.R)
            f = c.kelly_frac * m / m2 if m2 > 0 else 0.0
            return min(max(f, c.risk_min), c.risk_max)
        if c.mode == "dd":
            self.peak = max(self.peak, equity)
            dd = 1 - equity / self.peak if self.peak > 0 else 0.0
            return c.risk_min + (c.risk_max - c.risk_min) * max(0.0, 1 - dd / c.dd_max)
        return c.risk

    def on_close(self, pnl: float, risk_amount: float) -> None:
        if risk_amount > 0:
            self.R.append(pnl / risk_amount)

    def to_state(self) -> dict:
        return {"R": list(self.R), "peak": self.peak}

    def load_state(self, st: dict) -> None:
        self.R.extend(st.get("R", []))
        self.peak = st.get("peak", 0.0)
