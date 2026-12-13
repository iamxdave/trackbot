"""Zbieranie newsów z darmowych źródeł: RSS, Reddit, CryptoPanic (opcjonalnie), Fear & Greed."""
from __future__ import annotations

import asyncio
import calendar
import logging
import re
from collections import deque
from datetime import datetime
from typing import Callable
from urllib.parse import urlparse

import aiohttp
import feedparser

from trackbot.core.models import NewsItem, now_ms
from trackbot.news.sentiment import clean, score_text

log = logging.getLogger("news")

MARKET_WORDS = re.compile(r"\b(crypto|cryptocurrency|cryptocurrencies|stablecoins?|sec|fed|fomc|etf|binance|coinbase|"
                          r"tether|altcoins?|digital assets?)\b", re.I)


class NewsHub:
    def __init__(self, cfg: dict, on_item: Callable[[NewsItem], None] | None = None):
        self.cfg = cfg["news"]
        self.token = cfg["secrets"]["cryptopanic_token"]
        self.patterns = {sym: re.compile(r"\b(" + "|".join(map(re.escape, al)) + r")\b", re.I)
                         for sym, al in cfg["assets"].items()}
        self.items: deque[NewsItem] = deque(maxlen=1000)
        self.seen: set[str] = set()
        self.on_item = on_item
        self.half_life_ms = float(self.cfg["half_life_min"]) * 60_000
        self.max_age_ms = int(float(self.cfg["max_age_hours"]) * 3_600_000)
        self.started = now_ms()
        self.session: aiohttp.ClientSession | None = None
        self.fear_greed: dict | None = None
        self._last_on_demand = 0
        self._warned: set[str] = set()

    async def run(self) -> None:
        timeout = aiohttp.ClientTimeout(total=10)
        headers = {"User-Agent": "Mozilla/5.0 (trackbot research bot)"}
        async with aiohttp.ClientSession(timeout=timeout, headers=headers) as s:
            self.session = s
            loops = [self._loop(self.poll_rss, self.cfg["rss_poll_sec"], "rss"),
                     self._loop(self.poll_reddit, self.cfg["reddit_poll_sec"], "reddit"),
                     self._loop(self.poll_fear_greed, self.cfg["fear_greed_poll_sec"], "fear_greed")]
            if self.token:
                loops.append(self._loop(self.poll_cryptopanic, self.cfg["cryptopanic_poll_sec"], "cryptopanic"))
            await asyncio.gather(*loops)

    async def _loop(self, fn, interval: float, name: str) -> None:
        while True:
            try:
                await fn()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 – źródła newsów bywają niestabilne
                if name not in self._warned:
                    log.warning("Źródło %s nie działa: %s", name, e)
                    self._warned.add(name)
            await asyncio.sleep(float(interval))

    # ---------- źródła ----------
    async def poll_rss(self) -> None:
        await asyncio.gather(*(self._fetch_feed(u) for u in self.cfg["rss_feeds"]), return_exceptions=True)

    async def _fetch_feed(self, url: str) -> None:
        async with self.session.get(url) as r:
            text = await r.text()
        parsed = feedparser.parse(text)
        source = urlparse(url).netloc.replace("www.", "")
        for e in parsed.entries[:30]:
            st = e.get("published_parsed") or e.get("updated_parsed")
            ts = calendar.timegm(st) * 1000 if st else None
            self._ingest(source, e.get("title", ""), e.get("link", ""), ts, clean(e.get("summary", ""))[:300])

    async def poll_reddit(self) -> None:
        for sub in self.cfg["reddit_subs"]:
            async with self.session.get(f"https://www.reddit.com/r/{sub}/new.json", params={"limit": 25}) as r:
                r.raise_for_status()
                data = await r.json()
            for ch in data.get("data", {}).get("children", []):
                d = ch.get("data", {})
                self._ingest(f"reddit/{sub}", d.get("title", ""), "https://reddit.com" + d.get("permalink", ""),
                             int(float(d.get("created_utc", 0)) * 1000) or None)

    async def poll_cryptopanic(self) -> None:
        params = {"auth_token": self.token, "public": "true", "kind": "news"}
        async with self.session.get(self.cfg["cryptopanic_url"], params=params) as r:
            r.raise_for_status()
            data = await r.json()
        for it in data.get("results", []):
            ts = None
            if it.get("published_at"):
                ts = int(datetime.fromisoformat(it["published_at"].replace("Z", "+00:00")).timestamp() * 1000)
            self._ingest("cryptopanic", it.get("title", ""), it.get("url") or it.get("original_url") or "", ts,
                         clean(it.get("description", ""))[:300])

    async def poll_fear_greed(self) -> None:
        async with self.session.get("https://api.alternative.me/fng/", params={"limit": 1}) as r:
            data = await r.json(content_type=None)
        d = data["data"][0]
        self.fear_greed = {"value": int(d["value"]), "label": d["value_classification"]}

    async def check_now(self) -> None:
        """Natychmiastowe sprawdzenie newsów (wywoływane przy gwałtownym ruchu ceny)."""
        if self.session is None or now_ms() - self._last_on_demand < self.cfg["on_demand_min_interval_sec"] * 1000:
            return
        self._last_on_demand = now_ms()
        tasks = [self.poll_rss()] + ([self.poll_cryptopanic()] if self.token else [])
        await asyncio.gather(*tasks, return_exceptions=True)

    # ---------- przetwarzanie ----------
    def _ingest(self, source: str, title: str, url: str, ts: int | None, summary: str = "") -> None:
        title = clean(title)
        key = url or title
        if not title or key in self.seen:
            return
        self.seen.add(key)
        now = now_ms()
        ts = min(ts or now, now)
        if now - ts > self.max_age_ms:
            return
        text = f"{title}. {summary}"
        sentiment, impact, hits = score_text(text)
        assets = [sym for sym, pat in self.patterns.items() if pat.search(text)]
        item = NewsItem(source, title, url, ts, sentiment, impact, assets, bool(MARKET_WORDS.search(text)), hits)
        self.items.append(item)
        if self.on_item and ts >= self.started - 300_000:
            self.on_item(item)

    def score(self, symbol: str, ts: int | None = None) -> float:
        now = ts or now_ms()
        total = 0.0
        for it in self.items:
            age = now - it.ts
            if age > self.max_age_ms or it.impact == 0:
                continue
            w = 1.0 if symbol in it.assets else 0.5 if it.market else 0.0
            if w:
                total += it.sentiment * it.impact * w * 0.5 ** (age / self.half_life_ms)
        return max(-1.0, min(1.0, total))

    def recent(self, symbol: str | None = None, minutes: int = 60, limit: int = 10) -> list[NewsItem]:
        cutoff = now_ms() - minutes * 60_000
        out = [it for it in self.items if it.ts >= cutoff and (symbol is None or symbol in it.assets or it.market)]
        out.sort(key=lambda it: (abs(it.sentiment) * it.impact, it.ts), reverse=True)
        return out[:limit]
