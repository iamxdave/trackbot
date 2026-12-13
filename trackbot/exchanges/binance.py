from __future__ import annotations

import asyncio
import json
import logging
import time

import aiohttp
import websockets

from trackbot.core.models import BookTop, Candle, now_ms
from trackbot.exchanges.base import FeedHandler, MarketFeed

log = logging.getLogger("binance")


def parse_kline_row(r: list) -> Candle:
    # [open_time, o, h, l, c, volume, close_time, quote_vol, trades, taker_buy_base, taker_buy_quote, ignore]
    return Candle(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]), float(r[9]), int(r[8]),
                  closed=int(r[6]) < now_ms())


class BinanceFeed(MarketFeed):
    def __init__(self, cfg: dict):
        self.ws_url = cfg["exchange"]["ws_url"]
        self.rest_url = cfg["exchange"]["rest_url"].rstrip("/")

    async def fetch_klines(self, symbol: str, interval: str = "1m", limit: int = 1000,
                           start_ms: int | None = None, session: aiohttp.ClientSession | None = None) -> list[Candle]:
        params = {"symbol": symbol, "interval": interval, "limit": limit}
        if start_ms is not None:
            params["startTime"] = start_ms
        own = session is None
        session = session or aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20))
        try:
            async with session.get(f"{self.rest_url}/api/v3/klines", params=params) as r:
                r.raise_for_status()
                rows = await r.json()
        finally:
            if own:
                await session.close()
        return [parse_kline_row(row) for row in rows]

    async def server_time_offset(self, session: aiohttp.ClientSession) -> tuple[float, float]:
        """Zwraca (zegar lokalny - zegar Binance w ms, najlepszy RTT w ms)."""
        best = None
        for _ in range(5):
            t0 = time.time() * 1000
            async with session.get(f"{self.rest_url}/api/v3/time") as r:
                srv = (await r.json())["serverTime"]
            t1 = time.time() * 1000
            if best is None or t1 - t0 < best[1]:
                best = ((t0 + t1) / 2 - srv, t1 - t0)
        return best

    async def run(self, symbols: list[str], handler: FeedHandler) -> None:
        streams = []
        for s in symbols:
            s = s.lower()
            streams += [f"{s}@aggTrade", f"{s}@bookTicker", f"{s}@depth20@100ms", f"{s}@kline_1m"]
        url = f"{self.ws_url}?streams={'/'.join(streams)}"
        backoff = 1
        while True:
            try:
                async with websockets.connect(url, ping_interval=20, ping_timeout=20, max_size=2 ** 23,
                                              close_timeout=5) as ws:
                    log.info("WebSocket połączony (%d strumieni)", len(streams))
                    backoff = 1
                    await handler.on_connected()
                    async for raw in ws:
                        await self._dispatch(json.loads(raw), handler)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 – każde zerwanie = reconnect
                log.warning("WebSocket rozłączony: %s – ponawiam za %ss", e, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)

    async def _dispatch(self, msg: dict, h: FeedHandler) -> None:
        stream = msg.get("stream", "")
        d = msg.get("data") or {}
        sym, _, kind = stream.partition("@")
        sym = sym.upper()
        if kind == "aggTrade":
            await h.on_trade(sym, float(d["p"]), float(d["q"]), bool(d["m"]), int(d["T"]), int(d["E"]))
        elif kind == "bookTicker":
            await h.on_book(sym, BookTop(float(d["b"]), float(d["B"]), float(d["a"]), float(d["A"]), now_ms()))
        elif kind.startswith("depth"):
            await h.on_depth(sym, [(float(p), float(q)) for p, q in d.get("bids", [])],
                             [(float(p), float(q)) for p, q in d.get("asks", [])])
        elif kind.startswith("kline"):
            k = d["k"]
            await h.on_kline(sym, Candle(int(k["t"]), float(k["o"]), float(k["h"]), float(k["l"]), float(k["c"]),
                                         float(k["v"]), float(k["V"]), int(k["n"]), bool(k["x"])))
