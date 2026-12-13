"""Poziomy wsparcia i oporu z pivotów (lokalnych dołków/szczytów), bez patrzenia w przyszłość."""
from __future__ import annotations

from collections import deque

import numpy as np


def support_resistance(high: np.ndarray, low: np.ndarray, close: np.ndarray, atr: np.ndarray,
                       pivot_k: int = 5, lookback: int = 480, tol_atr: float = 0.5):
    """Zwraca (support, resistance, strength).

    Pivot low na świecy j jest potwierdzony dopiero na świecy j+k, więc nie ma look-ahead.
    strength = ile pivotów leży w strefie +-tol_atr*ATR wokół wsparcia (ile razy cena się od niego odbiła).
    """
    n = len(close)
    sup = np.full(n, np.nan)
    res = np.full(n, np.nan)
    strength = np.zeros(n)
    hl, ll, cl, al = high.tolist(), low.tolist(), close.tolist(), atr.tolist()
    lows: deque[tuple[int, float]] = deque()
    highs: deque[tuple[int, float]] = deque()

    for i in range(n):
        j = i - pivot_k
        if j >= pivot_k:
            if ll[j] <= min(ll[j - pivot_k:i + 1]):
                lows.append((j, ll[j]))
            if hl[j] >= max(hl[j - pivot_k:i + 1]):
                highs.append((j, hl[j]))
        limit = i - lookback
        while lows and lows[0][0] < limit:
            lows.popleft()
        while highs and highs[0][0] < limit:
            highs.popleft()

        c = cl[i]
        best = None
        for _, p in lows:
            if p <= c and (best is None or p > best):
                best = p
        if best is not None:
            sup[i] = best
            a = al[i]
            tol = tol_atr * a if a == a else 0.0
            strength[i] = sum(1 for _, p in lows if abs(p - best) <= tol)
        best_h = None
        for _, p in highs:
            if p >= c and (best_h is None or p < best_h):
                best_h = p
        if best_h is not None:
            res[i] = best_h
    return sup, res, strength
