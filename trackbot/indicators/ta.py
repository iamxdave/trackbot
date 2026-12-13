from __future__ import annotations

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view


def shift(x: np.ndarray, n: int = 1) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if 0 < n < len(x):
        out[n:] = x[:-n]
    return out


def _smooth(x: np.ndarray, alpha: float) -> np.ndarray:
    values = np.asarray(x, dtype=float).tolist()
    out = [0.0] * len(values)
    prev = float("nan")
    for i, v in enumerate(values):
        if v == v:
            prev = v if prev != prev else prev + alpha * (v - prev)
        out[i] = prev
    return np.array(out, dtype=float)


def ema(x: np.ndarray, n: int) -> np.ndarray:
    return _smooth(x, 2.0 / (n + 1))


def rma(x: np.ndarray, n: int) -> np.ndarray:
    """Wilder smoothing (używane w ATR i RSI)."""
    return _smooth(x, 1.0 / n)


def rolling_sum(x: np.ndarray, n: int) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        c = np.concatenate(([0.0], np.cumsum(x)))
        out[n - 1:] = c[n:] - c[:-n]
    return out


def rolling_mean(x: np.ndarray, n: int) -> np.ndarray:
    return rolling_sum(x, n) / n


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    mean = rolling_mean(x, n)
    var = rolling_mean(x * x, n) - mean * mean
    return np.sqrt(np.clip(var, 0.0, None))


def rolling_max(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = sliding_window_view(np.asarray(x, dtype=float), n).max(axis=1)
    return out


def rolling_min(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) >= n:
        out[n - 1:] = sliding_window_view(np.asarray(x, dtype=float), n).min(axis=1)
    return out


def true_range(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> np.ndarray:
    prev = shift(close, 1)
    if len(close):
        prev[0] = close[0]
    return np.maximum(high - low, np.maximum(np.abs(high - prev), np.abs(low - prev)))


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int = 14) -> np.ndarray:
    return rma(true_range(high, low, close), n)


def rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    close = np.asarray(close, dtype=float)
    if len(close) == 0:
        return np.array([])
    d = np.diff(close, prepend=close[0])
    up = rma(np.clip(d, 0, None), n)
    down = rma(np.clip(-d, 0, None), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 100.0 - 100.0 / (1.0 + up / down)
    out = np.where(down == 0, np.where(up == 0, 50.0, 100.0), out)
    return out
