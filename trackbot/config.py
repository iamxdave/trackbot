from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("TRACKBOT_DATA", str(ROOT / "data")))


def load_config(path: str | None = None) -> dict:
    load_dotenv(ROOT / ".env")
    cfg_path = Path(path or os.getenv("TRACKBOT_CONFIG") or ROOT / "config" / "config.yaml")
    with open(cfg_path, encoding="utf-8") as fh:
        cfg = yaml.safe_load(fh) or {}
    cfg["secrets"] = {
        "exchange_key": os.getenv("BINANCE_API_KEY", ""),
        "exchange_secret": os.getenv("BINANCE_API_SECRET", ""),
        "live_confirm": os.getenv("TRACKBOT_LIVE_CONFIRM", ""),
        "telegram_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "telegram_chat_id": os.getenv("TELEGRAM_CHAT_ID", ""),
        "cryptopanic_token": os.getenv("CRYPTOPANIC_TOKEN", ""),
        "dashboard_token": os.getenv("DASHBOARD_TOKEN", ""),
    }
    for sub in ("history", "logs", "reports"):
        (DATA_DIR / sub).mkdir(parents=True, exist_ok=True)
    return cfg
