from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path

import numpy as np

from trackbot.agent import Agent
from trackbot.config import DATA_DIR
from trackbot.data.history import history_path, load_history
from trackbot.features import ROW_KEYS, WARMUP, compute_features, feature_matrix
from trackbot.strategy.params import StrategyParams

log = logging.getLogger("backtest")

_PKG = Path(__file__).resolve().parent
_FEATURE_SOURCES = ("features.py", "indicators/ta.py", "indicators/levels.py", "indicators/orderflow.py",
                    "indicators/seasonality.py")


def _features_version() -> str:
    h = hashlib.sha1(",".join(ROW_KEYS).encode())
    for rel in _FEATURE_SOURCES:
        h.update((_PKG / rel).read_bytes())
    return h.hexdigest()[:16]


def load_feature_matrix(symbol: str) -> np.ndarray:
    """Cechy z pamięci podręcznej data/cache (liczone raz, przeliczane po zmianie historii lub kodu cech).

    Plik jest mapowany w pamięci, więc wszystkie procesy ewolucji współdzielą jedną kopię w RAM.
    """
    src = history_path(symbol)
    if not src.exists():
        raise FileNotFoundError(f"Brak historii {symbol}. Uruchom: python -m trackbot download")
    st = src.stat()
    meta = {"version": _features_version(), "size": st.st_size, "mtime_ns": st.st_mtime_ns}
    cache_dir = DATA_DIR / "cache"
    npy, meta_path = cache_dir / f"{symbol}_features.npy", cache_dir / f"{symbol}_features.json"
    if not (npy.exists() and meta_path.exists() and json.loads(meta_path.read_text(encoding="utf-8")) == meta):
        t0 = time.time()
        cache_dir.mkdir(parents=True, exist_ok=True)
        mat = feature_matrix(compute_features(load_history(symbol)))
        np.save(npy, mat)
        meta_path.write_text(json.dumps(meta), encoding="utf-8")
        log.info("%s: policzono cechy dla %d świec (%.0fs)", symbol, mat.shape[1], time.time() - t0)
    return np.load(npy, mmap_mode="r")


def prepared_from_matrix(symbol: str, mat: np.ndarray, train_fraction: float = 0.7) -> dict:
    n = mat.shape[1]
    split = WARMUP + int((n - WARMUP) * train_fraction)
    return {"symbol": symbol, "mat": mat, "n": n, "split": split}


def prepare_symbol(symbol: str, train_fraction: float = 0.7) -> dict:
    return prepared_from_matrix(symbol, load_feature_matrix(symbol), train_fraction)


def _row(mat: np.ndarray, i: int) -> dict:
    f = dict(zip(ROW_KEYS, mat[:, i].tolist()))
    f["open_time"] = int(f["open_time"])
    return f


def run_backtest(agent: Agent, prepared: dict, start: int, end: int, costs: dict, fast: bool = True) -> dict:
    """fast=True: bez pozycji pomijamy świece, na których sygnał wejścia jest niemożliwy (wynik identyczny)."""
    sym = prepared["symbol"]
    mat = prepared["mat"]
    start, end = max(start, 0), min(end, prepared["n"])
    half = float(costs["default_spread_bps"]) / 2 / 1e4
    cand = None
    if fast:
        cols = {k: mat[j, start:end] for j, k in enumerate(ROW_KEYS)}
        cand = np.flatnonzero(agent.strategy.entry_candidates(cols)) + start
    i = start
    while i < end:
        if cand is not None and sym not in agent.positions:
            k = int(np.searchsorted(cand, i))
            if k >= len(cand):
                break
            i = int(cand[k])
        f = _row(mat, i)
        ts = f["open_time"] + 60_000
        pos = agent.positions.get(sym)
        if pos is not None and f["low"] <= pos.stop:
            px = min(pos.stop, f["open"])
            intent = agent.force_exit(sym, "trailing_stop" if pos.stop > pos.entry_price else "stop_loss")
            if intent:
                agent.apply_fill(agent.paper_fill(intent, px, px, ts), intent)
        c = f["close"]
        bid, ask = c * (1 - half), c * (1 + half)
        for intent in agent.on_candle(sym, f, ts, bid, ask):
            agent.apply_fill(agent.paper_fill(intent, bid, ask, ts), intent)
        agent.update_drawdown()
        i += 1
    return agent.metrics()


def make_agent(params: StrategyParams, cfg: dict, agent_id: str = "bt") -> Agent:
    return Agent(agent_id, params, cfg["risk"]["paper"], float(cfg["arena"]["start_cash"]), cfg["costs"])


def evaluate(params: StrategyParams, cfg: dict, prepared: list[dict], segment: str) -> dict:
    """segment: train | val | all"""
    ev = cfg["evolution"]
    per = []
    for p in prepared:
        start, end = {"train": (WARMUP, p["split"]), "val": (p["split"], p["n"]), "all": (WARMUP, p["n"])}[segment]
        agent = make_agent(params, cfg)
        m = run_backtest(agent, p, start, end, cfg["costs"])
        days = max((end - start) / 1440, 1)
        # kara za brak transakcji liczona najwyżej za min_trades_cap_days dni – przy latach historii
        # nie może zmuszać botów do częstego handlu (który zjadają prowizje)
        min_trades = max(1, int(ev["min_trades"] * min(days, float(ev.get("min_trades_cap_days", 90))) / 30))
        m["fitness"] = agent.fitness(min_trades, float(ev["drawdown_penalty"]))
        m["symbol"] = p["symbol"]
        per.append(m)
    return {
        "fitness": sum(m["fitness"] for m in per) / len(per),
        "return_pct": sum(m["return_pct"] for m in per) / len(per),
        "max_dd_pct": max(m["max_dd_pct"] for m in per),
        "trades": sum(m["trades"] for m in per),
        "win_rate": (sum(m["win_rate"] * m["trades"] for m in per) / max(1, sum(m["trades"] for m in per))),
        "per_symbol": {m["symbol"]: {k: m[k] for k in ("return_pct", "max_dd_pct", "trades", "win_rate", "fitness")}
                       for m in per},
    }
