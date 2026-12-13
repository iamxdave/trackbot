from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum


def now_ms() -> int:
    return int(time.time() * 1000)


class Side(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


@dataclass(slots=True)
class Candle:
    open_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    taker_buy: float
    trades: int = 0
    closed: bool = True


@dataclass(slots=True)
class BookTop:
    bid: float
    bid_qty: float
    ask: float
    ask_qty: float
    ts: int

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @property
    def spread_bps(self) -> float:
        mid = self.mid
        return (self.ask - self.bid) / mid * 1e4 if mid > 0 else float("inf")


@dataclass(slots=True)
class OrderIntent:
    symbol: str
    side: Side
    qty: float
    reason: str
    stop: float = 0.0
    atr: float = 0.0
    score: float = 0.0


@dataclass(slots=True)
class Fill:
    symbol: str
    side: Side
    price: float
    qty: float
    fee: float
    ts: int
    reason: str
    pnl: float = 0.0


@dataclass(slots=True)
class NewsItem:
    source: str
    title: str
    url: str
    ts: int
    sentiment: float
    impact: float
    assets: list[str] = field(default_factory=list)
    market: bool = False
    hits: list[str] = field(default_factory=list)
