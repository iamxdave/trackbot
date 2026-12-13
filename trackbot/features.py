"""Liczenie cech rynku. Ten sam kod działa w backteście i na żywo, żeby wyniki były porównywalne."""
from __future__ import annotations

import numpy as np

from trackbot.core.models import Candle
from trackbot.indicators.levels import support_resistance
from trackbot.indicators.orderflow import buy_ratio, norm_delta
from trackbot.indicators.seasonality import seasonal_bias
from trackbot.indicators.ta import ema, rma, rolling_max, rolling_mean, rolling_min, rolling_std, rolling_sum, rsi, shift

WARMUP = 300

ROW_KEYS = ("open_time", "open", "high", "low", "close", "atr", "vol_z", "buy_ratio_5", "cvd_15",
            "htf_trend", "rsi", "ret_5", "support", "support_strength", "dist_support", "resistance",
            "dist_resistance", "breakout", "vwap_dist", "seasonal", "ready")


def candles_to_arrays(candles: list[Candle]) -> dict[str, np.ndarray]:
    return {
        "open_time": np.array([c.open_time for c in candles], dtype=np.int64),
        "open": np.array([c.open for c in candles], dtype=float),
        "high": np.array([c.high for c in candles], dtype=float),
        "low": np.array([c.low for c in candles], dtype=float),
        "close": np.array([c.close for c in candles], dtype=float),
        "volume": np.array([c.volume for c in candles], dtype=float),
        "taker_buy": np.array([c.taker_buy for c in candles], dtype=float),
    }


def compute_features(a: dict[str, np.ndarray], hourly: dict[int, float] | None = None) -> dict[str, np.ndarray]:
    t, o, h, l, c = a["open_time"], a["open"], a["high"], a["low"], a["close"]
    v, tb = a["volume"], a["taker_buy"]

    # "ATR" = typowy zakres ceny w 15 minut. Zakres 1-minutowy to szum mniejszy niż prowizja.
    atr15 = rma(rolling_max(h, 15) - rolling_min(l, 15), 60)
    safe_atr = np.where(atr15 > 0, atr15, np.nan)
    vs = rolling_std(v, 60)
    vol_z = (v - rolling_mean(v, 60)) / np.where(vs > 0, vs, np.nan)
    br5 = buy_ratio(v, tb, 5)
    cvd15 = norm_delta(v, tb, 15)
    htf_trend = (c - ema(c, 240)) / safe_atr
    rsi14 = rsi(c, 14)
    sup, res, strength = support_resistance(h, l, c, safe_atr)
    prior_high = shift(rolling_max(h, 60), 1)
    with np.errstate(invalid="ignore"):
        breakout = np.where(c > prior_high, 1.0, 0.0)
    ret5 = c / shift(c, 5) - 1.0
    vv = rolling_sum(v, 240)
    vwap = rolling_sum(c * v, 240) / np.where(vv > 0, vv, np.nan)
    seasonal = seasonal_bias(t, o, c, hourly)

    core = np.vstack([safe_atr, vol_z, br5, cvd15, htf_trend, rsi14, ret5])
    ready = (np.arange(len(c)) >= WARMUP) & np.all(np.isfinite(core), axis=0)

    return {
        "open_time": t, "open": o, "high": h, "low": l, "close": c,
        "atr": safe_atr, "vol_z": vol_z, "buy_ratio_5": br5, "cvd_15": cvd15,
        "htf_trend": htf_trend, "rsi": rsi14, "ret_5": ret5,
        "support": sup, "support_strength": strength, "dist_support": (c - sup) / safe_atr,
        "resistance": res, "dist_resistance": (res - c) / safe_atr,
        "breakout": breakout, "vwap_dist": (c - vwap) / safe_atr, "seasonal": seasonal,
        "ready": ready.astype(float),
    }


def rows_from_features(feats: dict[str, np.ndarray]) -> list[dict]:
    cols = [feats[k].tolist() for k in ROW_KEYS]
    return [dict(zip(ROW_KEYS, vals)) for vals in zip(*cols)]


def feature_matrix(feats: dict[str, np.ndarray]) -> np.ndarray:
    """Cechy jako jedna tablica (len(ROW_KEYS), n) – ~8 bajtów na wartość zamiast słownika na każdą świecę."""
    return np.vstack([np.asarray(feats[k], dtype=float) for k in ROW_KEYS])


def last_row(feats: dict[str, np.ndarray]) -> dict:
    return {k: feats[k][-1].item() for k in ROW_KEYS}
