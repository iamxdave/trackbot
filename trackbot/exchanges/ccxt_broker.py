"""Prawdziwe zlecenia przez ccxt (Binance i ~100 innych giełd tym samym kodem)."""
from __future__ import annotations

import ccxt.async_support as ccxt

from trackbot.core.models import Side
from trackbot.exchanges.base import Broker


class CcxtBroker(Broker):
    def __init__(self, exchange_id: str, api_key: str, secret: str, testnet: bool, fee_rate: float = 0.001):
        cls = getattr(ccxt, exchange_id)
        self.ex = cls({"apiKey": api_key, "secret": secret, "enableRateLimit": True,
                       "options": {"defaultType": "spot", "adjustForTimeDifference": True}})
        if testnet:
            self.ex.set_sandbox_mode(True)
        self.fee_rate = fee_rate
        self.by_id: dict[str, dict] = {}

    async def start(self) -> None:
        await self.ex.load_markets()
        self.by_id = {m["id"]: m for m in self.ex.markets.values() if m.get("spot")}

    def _market(self, symbol: str) -> dict:
        if symbol not in self.by_id:
            raise ValueError(f"Nieznany rynek {symbol}")
        return self.by_id[symbol]

    def base_quote(self, symbol: str) -> tuple[str, str]:
        m = self._market(symbol)
        return m["base"], m["quote"]

    async def free_balance(self, asset: str) -> float:
        bal = await self.ex.fetch_balance()
        return float((bal.get("free") or {}).get(asset) or 0.0)

    async def market_order(self, symbol: str, side: Side, qty: float) -> tuple[float, float, float]:
        m = self._market(symbol)
        sym = m["symbol"]
        amount = float(self.ex.amount_to_precision(sym, qty))
        if amount <= 0:
            raise ValueError("Ilość po zaokrągleniu = 0")
        order = await self.ex.create_order(sym, "market", side.value.lower(), amount)
        if not order.get("average") or order.get("status") != "closed":
            order = await self.ex.fetch_order(order["id"], sym)
        filled = float(order.get("filled") or amount)
        avg = float(order.get("average") or order.get("price") or 0.0)
        fee = 0.0
        fees = order.get("fees") or ([order["fee"]] if order.get("fee") else [])
        for fe in fees:
            if not fe or fe.get("cost") is None:
                continue
            cost = float(fe["cost"])
            if fe.get("currency") == m["quote"]:
                fee += cost
            elif fe.get("currency") == m["base"]:
                fee += cost * avg
            else:  # np. prowizja w BNB – szacujemy
                fee += avg * filled * self.fee_rate * 0.75
        if not fees:
            fee = avg * filled * self.fee_rate
        return avg, filled, fee

    async def close(self) -> None:
        await self.ex.close()
