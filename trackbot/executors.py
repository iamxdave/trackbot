from __future__ import annotations

import asyncio
import logging
import time

from trackbot.agent import Agent
from trackbot.core.models import Fill, OrderIntent, Side, now_ms
from trackbot.exchanges.base import Broker

log = logging.getLogger("executor")


class PaperExecutor:
    """Wykonanie na niby: natychmiast, po cenie z order booka + poślizg + prowizja."""
    mode = "paper"

    def __init__(self, engine):
        self.engine = engine

    def submit(self, agent: Agent, intent: OrderIntent, bid: float, ask: float, ts: int) -> None:
        fill = agent.paper_fill(intent, bid, ask, ts)
        agent.apply_fill(fill, intent)
        self.engine.on_fill(agent, fill, self.mode)


class LiveExecutor:
    """Prawdziwe zlecenia. Wysyłane w tle, żeby nie blokować strumienia danych."""
    mode = "live"

    def __init__(self, engine, broker: Broker):
        self.engine = engine
        self.broker = broker

    def submit(self, agent: Agent, intent: OrderIntent, bid: float, ask: float, ts: int) -> None:
        if intent.side == Side.BUY:
            agent.entering.add(intent.symbol)
        asyncio.get_running_loop().create_task(self._run(agent, intent, bid))

    async def _run(self, agent: Agent, intent: OrderIntent, bid: float) -> None:
        sym = intent.symbol
        try:
            qty = intent.qty
            if intent.side == Side.SELL:
                base, _ = self.broker.base_quote(sym)
                qty = min(qty, await self.broker.free_balance(base))
                if qty * bid < agent.min_notional:
                    fill = Fill(sym, Side.SELL, bid, qty, 0.0, now_ms(), intent.reason + "_resztka")
                    agent.apply_fill(fill, intent)
                    self.engine.on_fill(agent, fill, self.mode)
                    return
            t0 = time.perf_counter()
            price, filled, fee = await self.broker.market_order(sym, intent.side, qty)
            latency = (time.perf_counter() - t0) * 1000
            fill = Fill(sym, intent.side, price, filled, fee, now_ms(), intent.reason)
            agent.apply_fill(fill, intent)
            self.engine.on_fill(agent, fill, self.mode, latency)
        except Exception as e:  # noqa: BLE001
            log.exception("Zlecenie nieudane")
            self.engine.add_event("error", sym, f"Zlecenie {intent.side.value} nieudane: {e}", notify=True)
            pos = agent.positions.get(sym)
            if pos:
                pos.exiting = False
        finally:
            agent.entering.discard(sym)
