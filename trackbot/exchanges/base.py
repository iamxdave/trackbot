"""Interfejsy, dzięki którym można podpiąć inną giełdę / rynek (np. akcje przez Alpaca)."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Protocol

from trackbot.core.models import BookTop, Candle, Side


class FeedHandler(Protocol):
    async def on_connected(self) -> None: ...
    async def on_trade(self, symbol: str, price: float, qty: float, buyer_maker: bool, trade_ts: int, event_ts: int) -> None: ...
    async def on_book(self, symbol: str, book: BookTop) -> None: ...
    async def on_depth(self, symbol: str, bids: list[tuple[float, float]], asks: list[tuple[float, float]]) -> None: ...
    async def on_kline(self, symbol: str, candle: Candle) -> None: ...


class MarketFeed(ABC):
    """Dane rynkowe w czasie rzeczywistym (WebSocket) + historia (REST)."""

    @abstractmethod
    async def fetch_klines(self, symbol: str, interval: str = "1m", limit: int = 1000,
                           start_ms: int | None = None) -> list[Candle]: ...

    @abstractmethod
    async def run(self, symbols: list[str], handler: FeedHandler) -> None: ...


class Broker(ABC):
    """Składanie prawdziwych zleceń."""

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def free_balance(self, asset: str) -> float: ...

    @abstractmethod
    def base_quote(self, symbol: str) -> tuple[str, str]: ...

    @abstractmethod
    async def market_order(self, symbol: str, side: Side, qty: float) -> tuple[float, float, float]:
        """Zwraca (średnia cena, wypełniona ilość, prowizja w walucie kwotowanej)."""

    @abstractmethod
    async def close(self) -> None: ...
