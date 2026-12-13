"""Szybka ocena wydźwięku nagłówka słownikiem (mikrosekundy). Model LLM można dodać później (sekundy)."""
from __future__ import annotations

import re

LEXICON: dict[str, float] = {
    # pozytywne
    "etf approval": 0.9, "approves": 0.6, "approved": 0.6, "adoption": 0.4, "partnership": 0.4,
    "listing": 0.5, "will list": 0.6, "bullish": 0.5, "surge": 0.5, "surges": 0.5, "soar": 0.5, "soars": 0.5,
    "rally": 0.5, "rallies": 0.5, "record high": 0.6, "all-time high": 0.6, "inflow": 0.4, "inflows": 0.4,
    "accumulate": 0.4, "accumulates": 0.4, "buys": 0.3, "rate cut": 0.6, "upgrade": 0.4, "strategic reserve": 0.6,
    "breakout": 0.4, "short squeeze": 0.5, "jumps": 0.4, "gains": 0.3,
    # negatywne
    "hack": -0.9, "hacked": -0.9, "exploit": -0.9, "stolen": -0.8, "drained": -0.8, "lawsuit": -0.6,
    "sues": -0.6, "charges": -0.6, "ban": -0.7, "bans": -0.7, "crackdown": -0.6, "delist": -0.7,
    "delisting": -0.7, "bankrupt": -0.9, "bankruptcy": -0.9, "insolvent": -0.9, "liquidation": -0.5,
    "liquidations": -0.5, "crash": -0.6, "crashes": -0.6, "plunge": -0.6, "plunges": -0.6, "dump": -0.5,
    "bearish": -0.5, "outflow": -0.4, "outflows": -0.4, "sell-off": -0.5, "selloff": -0.5, "rate hike": -0.6,
    "fraud": -0.8, "investigation": -0.5, "halts": -0.5, "rejects": -0.6, "rejected": -0.6, "tumbles": -0.5,
    "slides": -0.4, "falls": -0.3, "drops": -0.3,
}

_PATTERNS = [(k, re.compile(r"\b" + re.escape(k) + r"\b", re.I), w) for k, w in LEXICON.items()]
_TAGS = re.compile(r"<[^>]+>")


def clean(text: str) -> str:
    return _TAGS.sub(" ", text or "").strip()


def score_text(text: str) -> tuple[float, float, list[str]]:
    """Zwraca (wydźwięk -1..1, siła 0..1, trafione słowa)."""
    hits, total, strongest = [], 0.0, 0.0
    for word, pat, w in _PATTERNS:
        if pat.search(text):
            hits.append(word)
            total += w
            strongest = max(strongest, abs(w))
    if not hits:
        return 0.0, 0.0, []
    return max(-1.0, min(1.0, total)), min(1.0, 0.3 + 0.7 * strongest), hits
