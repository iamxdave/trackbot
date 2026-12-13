from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

from aiohttp import web

log = logging.getLogger("dashboard")
INDEX = Path(__file__).with_name("index.html")


async def serve_dashboard(engine) -> None:
    cfg = engine.cfg["dashboard"]
    token = engine.cfg["secrets"]["dashboard_token"]

    async def index(_req: web.Request) -> web.Response:
        return web.Response(text=INDEX.read_text(encoding="utf-8"), content_type="text/html")

    async def state(req: web.Request) -> web.Response:
        if token and req.query.get("token") != token and req.headers.get("X-Token") != token:
            raise web.HTTPUnauthorized()
        return web.json_response(engine.snapshot(), dumps=lambda o: json.dumps(o, default=str))

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/api/state", state)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, cfg["host"], int(cfg["port"]))
    await site.start()
    log.info("Panel: http://%s:%s", cfg["host"], cfg["port"])
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
