"""Genom strategii: parametry, które ewoluują między botami."""
from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from trackbot.strategy.genome import Genome

# nazwa -> (min, max)
PARAM_SPACE: dict[str, tuple[float, float]] = {
    "w_flow": (0.0, 3.0),
    "w_cvd": (0.0, 3.0),
    "w_volume": (0.0, 2.0),
    "w_trend": (0.0, 2.0),
    "w_support": (0.0, 2.0),
    "w_season": (0.0, 1.5),
    "entry_threshold": (0.05, 0.6),
    "support_zone_atr": (0.1, 2.0),
    "breakout_vol_z": (1.5, 5.0),
    "rsi_max": (55.0, 85.0),
    "stop_atr": (0.5, 6.0),
    "stop_buffer_atr": (0.1, 3.0),
    "trail_atr": (0.5, 8.0),
    "trail_activate_atr": (0.3, 6.0),
    "exit_buy_ratio": (0.0, 0.48),      # 0 = wyjście na presji sprzedaży wyłączone
    "exit_cvd": (0.05, 0.5),
    "exit_vol_z": (0.5, 3.0),
    "exit_score": (0.1, 1.0),           # 1 = wyjście na odwróceniu sygnału praktycznie wyłączone
    "news_veto": (0.2, 0.8),
    "max_hold_bars": (30, 4320),
    "reentry_cooldown_bars": (0, 180),
    "min_trend": (-3.0, 2.0),
    "risk_per_trade": (0.0025, 0.03),
}
INT_PARAMS = {"max_hold_bars", "reentry_cooldown_bars"}


@dataclass
class StrategyParams(Genome):
    w_flow: float = 1.5
    w_cvd: float = 1.0
    w_volume: float = 0.8
    w_trend: float = 0.8
    w_support: float = 1.0
    w_season: float = 0.3
    w_book: float = 0.7   # nieużywane (zgodność starych plików); order book nie wchodzi do wyniku
    w_news: float = 0.8   # nieużywane (zgodność starych plików); newsy działają tylko jako news_veto
    entry_threshold: float = 0.35
    support_zone_atr: float = 0.5
    breakout_vol_z: float = 2.5
    rsi_max: float = 72.0
    stop_atr: float = 1.0
    stop_buffer_atr: float = 0.3
    trail_atr: float = 1.5
    trail_activate_atr: float = 1.0
    exit_buy_ratio: float = 0.40
    exit_cvd: float = 0.20
    exit_vol_z: float = 1.5
    exit_score: float = 0.35
    news_veto: float = 0.5
    max_hold_bars: int = 240
    reentry_cooldown_bars: int = 30
    min_trend: float = 0.0
    risk_per_trade: float = 0.01

    SPACE: ClassVar[dict[str, tuple[float, float]]] = PARAM_SPACE
    INTS: ClassVar[frozenset[str]] = frozenset(INT_PARAMS)
