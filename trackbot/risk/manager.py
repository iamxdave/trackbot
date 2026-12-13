from __future__ import annotations

DAY_MS = 86_400_000


class RiskManager:
    """Twarde limity, których strategia nie może obejść."""

    def __init__(self, cfg: dict):
        self.max_risk = float(cfg["max_risk_per_trade"])
        self.max_daily_loss = float(cfg["max_daily_loss"])
        self.max_position_pct = float(cfg["max_position_pct"])
        self.max_open = int(cfg["max_open_positions"])
        self.max_consecutive = int(cfg["max_consecutive_losses"])
        self.cooldown_ms = int(cfg["cooldown_minutes"]) * 60_000
        self.min_stop_pct = float(cfg["min_stop_pct"])
        self.max_spread_bps = float(cfg["max_spread_bps"])
        self.day = -1
        self.day_start_equity = 0.0
        self.halted_day = -1
        self.consecutive_losses = 0
        self.paused_until = 0
        self.kill_switch = False

    def new_tick(self, ts: int, equity: float) -> bool:
        """Zwraca True, jeśli właśnie przekroczono dzienny limit straty."""
        day = ts // DAY_MS
        if day != self.day:
            self.day = day
            self.day_start_equity = equity
        if self.halted_day != day and equity <= self.day_start_equity * (1 - self.max_daily_loss):
            self.halted_day = day
            return True
        return False

    def can_open(self, ts: int, open_positions: int) -> tuple[bool, str]:
        if self.kill_switch:
            return False, "kill switch"
        if self.halted_day == ts // DAY_MS:
            return False, "dzienny limit straty"
        if ts < self.paused_until:
            return False, "przerwa po serii strat"
        if open_positions >= self.max_open:
            return False, "limit otwartych pozycji"
        return True, ""

    def position_size(self, equity: float, cash: float, price: float, stop: float,
                      risk_pct: float, fee_rate: float) -> float:
        if price <= 0 or equity <= 0:
            return 0.0
        risk_pct = min(risk_pct, self.max_risk)
        dist = max(price - stop, price * self.min_stop_pct)
        qty = equity * risk_pct / dist
        qty = min(qty, equity * self.max_position_pct / price, cash / (price * (1 + fee_rate) * 1.002))
        return max(qty, 0.0)

    def on_trade_closed(self, ts: int, pnl: float) -> None:
        if pnl < 0:
            self.consecutive_losses += 1
            if self.consecutive_losses >= self.max_consecutive:
                self.paused_until = ts + self.cooldown_ms
                self.consecutive_losses = 0
        else:
            self.consecutive_losses = 0

    def status(self, ts: int) -> str:
        ok, why = self.can_open(ts, 0)
        return "OK" if ok else why

    def to_dict(self) -> dict:
        return {"day": self.day, "day_start_equity": self.day_start_equity, "halted_day": self.halted_day,
                "consecutive_losses": self.consecutive_losses, "paused_until": self.paused_until}

    def load(self, d: dict) -> None:
        for k, v in d.items():
            if hasattr(self, k):
                setattr(self, k, v)
