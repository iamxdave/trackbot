"""Order flow: kto naprawdę kupuje, a kto sprzedaje.

Binance oznacza każdą transakcję stroną agresora (kto "uderzył" w order book).
Agresywni kupujący = ludzie, którzy chcą wejść TERAZ – to jest "ludzie kupują dużo".
"""
from __future__ import annotations

from collections import deque

import numpy as np

from trackbot.indicators.ta import rolling_sum


def buy_ratio(volume: np.ndarray, taker_buy: np.ndarray, n: int) -> np.ndarray:
    """Udział agresywnych kupujących w wolumenie (0..1, 0.5 = równowaga)."""
    total = rolling_sum(volume, n)
    buys = rolling_sum(taker_buy, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(total > 0, buys / total, 0.5)


def norm_delta(volume: np.ndarray, taker_buy: np.ndarray, n: int) -> np.ndarray:
    """Znormalizowana delta wolumenu (CVD z okna n), zakres -1..1."""
    total = rolling_sum(volume, n)
    delta = rolling_sum(2 * np.asarray(taker_buy, float) - np.asarray(volume, float), n)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(total > 0, delta / total, 0.0)


def book_imbalance(bids: list[tuple[float, float]], asks: list[tuple[float, float]], levels: int = 10) -> float:
    """Nierównowaga order booka: +1 = same zlecenia kupna, -1 = same sprzedaży."""
    b = sum(q for _, q in bids[:levels])
    a = sum(q for _, q in asks[:levels])
    return (b - a) / (b + a) if (b + a) > 0 else 0.0


class BurstDetector:
    """Wykrywa w ciągu sekund nagły skok wolumenu z ruchem ceny (początek "boomu" lub paniki)."""

    def __init__(self, window_sec: float = 5, baseline_sec: float = 300, volume_mult: float = 4.0,
                 min_move_bps: float = 8, cooldown_sec: float = 30):
        self.window_ms = int(window_sec * 1000)
        self.baseline_ms = int(baseline_sec * 1000)
        self.volume_mult = volume_mult
        self.min_move_bps = min_move_bps
        self.cooldown_ms = int(cooldown_sec * 1000)
        self.base: deque[tuple[int, float]] = deque()
        self.base_vol = 0.0
        self.win: deque[tuple[int, float, float, float]] = deque()
        self.win_vol = 0.0
        self.win_signed = 0.0
        self.start_ts: int | None = None
        self.last_fire = 0

    def update(self, ts: int, price: float, qty: float, aggressor_buy: bool) -> dict | None:
        if self.start_ts is None:
            self.start_ts = ts
        signed = qty if aggressor_buy else -qty
        self.base.append((ts, qty))
        self.base_vol += qty
        while self.base and self.base[0][0] < ts - self.baseline_ms:
            self.base_vol -= self.base.popleft()[1]
        self.win.append((ts, price, qty, signed))
        self.win_vol += qty
        self.win_signed += signed
        while self.win and self.win[0][0] < ts - self.window_ms:
            _, _, q, s = self.win.popleft()
            self.win_vol -= q
            self.win_signed -= s
        self.base_vol = max(self.base_vol, 0.0)

        if ts - self.start_ts < self.baseline_ms // 2 or not self.win:
            return None
        expected = self.base_vol * self.window_ms / self.baseline_ms
        if expected <= 0 or self.win_vol <= 0:
            return None
        mult = self.win_vol / expected
        first_price = self.win[0][1]
        move_bps = (price - first_price) / first_price * 1e4
        if mult >= self.volume_mult and abs(move_bps) >= self.min_move_bps and ts - self.last_fire >= self.cooldown_ms:
            self.last_fire = ts
            return {
                "ts": ts,
                "direction": "up" if move_bps > 0 else "down",
                "volume_mult": mult,
                "move_bps": move_bps,
                "delta": self.win_signed / self.win_vol,
                "price": price,
            }
        return None
