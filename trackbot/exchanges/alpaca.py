"""Miejsce na moduł akcji (NVDA, MU...) – zaplanowany w docs/08_ROADMAPA.md.

Alpaca daje za darmo: paper trading, WebSocket z danymi IEX (wss://stream.data.alpaca.markets/v2/iex)
i REST z historią. Implementacja ma spełniać te same interfejsy co BinanceFeed / CcxtBroker,
więc reszta bota (strategia, ryzyko, arena) nie wymaga zmian.

Różnice, które trzeba obsłużyć:
- handel tylko w godzinach sesji (15:30-22:00 czasu PL), luki cenowe na otwarciu,
- IEX to ~2-3% wolumenu rynku -> brak pełnej informacji o stronie agresora (taker_buy),
  więc order flow trzeba przybliżać regułą tick (cena w górę = kupujący),
- reguła PDT w USA dla kont < 25k USD.
"""
from __future__ import annotations

from trackbot.exchanges.base import MarketFeed


class AlpacaFeed(MarketFeed):
    def __init__(self, cfg: dict):
        raise NotImplementedError("Moduł akcji (Alpaca) jest w planach – patrz docs/08_ROADMAPA.md")

    async def fetch_klines(self, symbol, interval="1m", limit=1000, start_ms=None):
        raise NotImplementedError

    async def run(self, symbols, handler):
        raise NotImplementedError
