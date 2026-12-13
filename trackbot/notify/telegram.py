from __future__ import annotations

import asyncio
import logging

import aiohttp

log = logging.getLogger("telegram")


class Notifier:
    def __init__(self, cfg: dict):
        s = cfg["secrets"]
        self.token = s["telegram_token"]
        self.chat_id = s["telegram_chat_id"]
        self.enabled = bool(cfg["telegram"]["enabled"] and self.token and self.chat_id)
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=200)

    def send(self, text: str) -> None:
        if not self.enabled:
            return
        try:
            self.queue.put_nowait(text[:4000])
        except asyncio.QueueFull:
            pass

    async def run(self) -> None:
        if not self.enabled:
            return
        url = f"https://api.telegram.org/bot{self.token}/sendMessage"
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            while True:
                text = await self.queue.get()
                try:
                    async with s.post(url, json={"chat_id": self.chat_id, "text": text,
                                                 "disable_web_page_preview": True}) as r:
                        if r.status != 200:
                            log.warning("Telegram %s: %s", r.status, await r.text())
                except Exception as e:  # noqa: BLE001
                    log.warning("Telegram: %s", e)
                await asyncio.sleep(1.1)
