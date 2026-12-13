"""Bot = genom strategii + portfel + menedżer ryzyka. Ten sam obiekt działa w backteście, na niby i na żywo."""
from __future__ import annotations

from dataclasses import asdict, dataclass

from trackbot.core.models import Fill, OrderIntent, Side
from trackbot.risk.manager import RiskManager
from trackbot.strategy.params import StrategyParams
from trackbot.strategy.pressure import EntrySignal, PressureStrategy


@dataclass
class Position:
    symbol: str
    qty: float
    entry_price: float
    entry_ts: int
    stop: float
    initial_stop: float
    highest: float
    atr: float
    setup: str
    entry_fee: float = 0.0
    bars_held: int = 0
    exiting: bool = False


@dataclass
class PendingEntry:
    signal: EntrySignal
    atr: float
    expires: int


def fitness_score(ret: float, max_dd: float, trades: int, min_trades: int, dd_penalty: float) -> float:
    f = ret - dd_penalty * max_dd
    if trades < min_trades:
        f -= 0.01 * (min_trades - trades)
    return f


class Agent:
    def __init__(self, agent_id: str, params: StrategyParams, risk_cfg: dict, start_cash: float, costs: dict,
                 generation: int = 0, parent: str = "", entry_wait_sec: float = 20, created_ts: int = 0):
        self.id = agent_id
        self.params = params
        self.strategy = PressureStrategy(params)
        self.risk = RiskManager(risk_cfg)
        self.start_cash = start_cash
        self.cash = start_cash
        self.fee_rate = float(costs["fee_rate"])
        self.slippage = float(costs["slippage_bps"]) / 1e4
        self.min_notional = float(costs.get("min_notional", 10))
        self.entry_wait_ms = int(entry_wait_sec * 1000)
        self.generation = generation
        self.parent = parent
        self.created_ts = created_ts
        self.positions: dict[str, Position] = {}
        self.pending: dict[str, PendingEntry] = {}
        self.entering: set[str] = set()
        self.cooldown_until: dict[str, int] = {}
        self.prices: dict[str, float] = {}
        self.trades = 0
        self.wins = 0
        self.gross_profit = 0.0
        self.gross_loss = 0.0
        self.peak_equity = start_cash
        self.max_dd = 0.0
        self.closed: list[dict] = []
        self.note = ""

    # ---------- wycena ----------
    def equity(self) -> float:
        return self.cash + sum(p.qty * self.prices.get(s, p.entry_price) for s, p in self.positions.items())

    def update_drawdown(self) -> None:
        eq = self.equity()
        if eq > self.peak_equity:
            self.peak_equity = eq
        elif self.peak_equity > 0:
            self.max_dd = max(self.max_dd, 1 - eq / self.peak_equity)

    def _trail(self, pos: Position) -> None:
        p = self.params
        if pos.atr > 0 and pos.highest >= pos.entry_price + p.trail_activate_atr * pos.atr:
            pos.stop = max(pos.stop, pos.highest - p.trail_atr * pos.atr)

    # ---------- decyzje ----------
    def on_candle(self, symbol: str, f: dict, ts: int, bid: float, ask: float,
                  news: float | None = None, book: float | None = None, final: bool = True) -> list[OrderIntent]:
        self.prices[symbol] = f["close"] if final else (bid + ask) / 2
        if self.risk.new_tick(ts, self.equity()):
            self.note = "dzienny limit straty – stop do końca dnia"

        pos = self.positions.get(symbol)
        if pos is not None:
            if pos.exiting:
                return []
            if final:
                pos.bars_held += 1
                pos.highest = max(pos.highest, f["high"])
                if f["ready"]:
                    pos.atr = f["atr"]
                self._trail(pos)
            reason = self.strategy.exit_reason(f, pos.bars_held, news, book)
            return [self._exit_intent(pos, reason)] if reason else []

        if symbol in self.entering or ts < self.cooldown_until.get(symbol, 0):
            return []
        sig = self.strategy.entry_signal(f, news, book)
        if sig is None:
            return []
        ok, why = self.risk.can_open(ts, len(self.positions))
        if not ok:
            self.note = f"{symbol}: sygnał {sig.setup} zablokowany ({why})"
            return []
        spread_bps = (ask - bid) / ((ask + bid) / 2) * 1e4 if ask > 0 else 0.0
        if spread_bps > self.risk.max_spread_bps:
            self.pending[symbol] = PendingEntry(sig, f["atr"], ts + self.entry_wait_ms)
            self.note = f"{symbol}: czekam na lepszy spread ({spread_bps:.1f} bps)"
            return []
        intent = self._entry_intent(symbol, sig, f["atr"], ask)
        return [intent] if intent else []

    def on_tick(self, symbol: str, bid: float, ask: float, ts: int) -> list[OrderIntent]:
        self.prices[symbol] = (bid + ask) / 2
        pos = self.positions.get(symbol)
        if pos is not None:
            if pos.exiting:
                return []
            if bid > pos.highest:
                pos.highest = bid
                self._trail(pos)
            if bid <= pos.stop:
                return [self._exit_intent(pos, "trailing_stop" if pos.stop > pos.entry_price else "stop_loss")]
            return []
        pend = self.pending.get(symbol)
        if pend is not None and symbol not in self.entering:
            if ts > pend.expires:
                del self.pending[symbol]
                self.note = f"{symbol}: sygnał wygasł (zbyt szeroki spread)"
            elif (ask - bid) / ((ask + bid) / 2) * 1e4 <= self.risk.max_spread_bps:
                del self.pending[symbol]
                ok, _ = self.risk.can_open(ts, len(self.positions))
                if ok and ask > pend.signal.stop:
                    intent = self._entry_intent(symbol, pend.signal, pend.atr, ask)
                    return [intent] if intent else []
        return []

    def force_exit(self, symbol: str, reason: str) -> OrderIntent | None:
        pos = self.positions.get(symbol)
        if pos is None or pos.exiting:
            return None
        return self._exit_intent(pos, reason)

    def _entry_intent(self, symbol: str, sig: EntrySignal, atr: float, ask: float) -> OrderIntent | None:
        # stop musi być dalej niż koszty transakcji + szum, inaczej prowizje zjadają wynik
        stop = min(sig.stop, ask * (1 - self.risk.min_stop_pct))
        qty = self.risk.position_size(self.equity(), self.cash, ask, stop, self.params.risk_per_trade, self.fee_rate)
        if qty * ask < self.min_notional:
            self.note = f"{symbol}: pozycja poniżej minimum giełdy"
            return None
        return OrderIntent(symbol, Side.BUY, qty, sig.setup, stop=stop, atr=atr, score=sig.score)

    def _exit_intent(self, pos: Position, reason: str) -> OrderIntent:
        pos.exiting = True
        return OrderIntent(pos.symbol, Side.SELL, pos.qty, reason)

    # ---------- wykonanie ----------
    def paper_fill(self, intent: OrderIntent, bid: float, ask: float, ts: int) -> Fill:
        if intent.side == Side.BUY:
            price = ask * (1 + self.slippage)
        else:
            price = bid * (1 - self.slippage)
        return Fill(intent.symbol, intent.side, price, intent.qty, price * intent.qty * self.fee_rate, ts, intent.reason)

    def apply_fill(self, fill: Fill, intent: OrderIntent) -> None:
        if fill.side == Side.BUY:
            self.cash -= fill.price * fill.qty + fill.fee
            self.positions[fill.symbol] = Position(
                fill.symbol, fill.qty, fill.price, fill.ts, intent.stop, intent.stop, fill.price,
                intent.atr, intent.reason, entry_fee=fill.fee)
            self.prices[fill.symbol] = fill.price
            self.note = f"KUPNO {fill.symbol} ({intent.reason}, wynik {intent.score:+.2f})"
            return
        pos = self.positions.pop(fill.symbol, None)
        self.cash += fill.price * fill.qty - fill.fee
        if pos is None:
            return
        pnl = fill.price * fill.qty - fill.fee - (pos.entry_price * pos.qty + pos.entry_fee)
        fill.pnl = pnl
        self.trades += 1
        if pnl > 0:
            self.wins += 1
            self.gross_profit += pnl
        else:
            self.gross_loss += -pnl
        self.risk.on_trade_closed(fill.ts, pnl)
        if pnl <= 0:
            self.cooldown_until[fill.symbol] = fill.ts + self.params.reentry_cooldown_bars * 60_000
        self.closed.append({"symbol": fill.symbol, "setup": pos.setup, "entry": pos.entry_price, "exit": fill.price,
                            "qty": pos.qty, "pnl": pnl, "reason": fill.reason, "entry_ts": pos.entry_ts, "exit_ts": fill.ts})
        self.closed = self.closed[-200:]
        self.note = f"SPRZEDAŻ {fill.symbol} ({fill.reason}, PnL {pnl:+.2f})"

    # ---------- statystyki ----------
    def fitness(self, min_trades: int, dd_penalty: float) -> float:
        return fitness_score(self.equity() / self.start_cash - 1, self.max_dd, self.trades, min_trades, dd_penalty)

    def metrics(self, ts: int = 0, min_trades: int = 3, dd_penalty: float = 1.5) -> dict:
        eq = self.equity()
        pf = self.gross_profit / self.gross_loss if self.gross_loss > 0 else (99.0 if self.gross_profit > 0 else 0.0)
        return {
            "id": self.id, "generation": self.generation, "parent": self.parent,
            "equity": eq, "return_pct": (eq / self.start_cash - 1) * 100, "max_dd_pct": self.max_dd * 100,
            "trades": self.trades, "win_rate": self.wins / self.trades * 100 if self.trades else 0.0,
            "profit_factor": min(pf, 99.0), "risk_per_trade_pct": self.params.risk_per_trade * 100,
            "fitness": self.fitness(min_trades, dd_penalty), "risk_status": self.risk.status(ts) if ts else "",
            "note": self.note,
            "positions": [{"symbol": p.symbol, "qty": p.qty, "entry": p.entry_price, "stop": p.stop,
                           "setup": p.setup, "price": self.prices.get(p.symbol, p.entry_price)}
                          for p in self.positions.values()],
        }

    def to_state(self) -> dict:
        return {
            "id": self.id, "params": self.params.to_dict(), "start_cash": self.start_cash, "cash": self.cash,
            "generation": self.generation, "parent": self.parent, "created_ts": self.created_ts,
            "positions": [asdict(p) | {"exiting": False} for p in self.positions.values()],
            "stats": {"trades": self.trades, "wins": self.wins, "gross_profit": self.gross_profit,
                      "gross_loss": self.gross_loss, "peak_equity": self.peak_equity, "max_dd": self.max_dd},
            "risk": self.risk.to_dict(), "closed": self.closed[-50:],
        }

    @classmethod
    def from_state(cls, st: dict, risk_cfg: dict, costs: dict, entry_wait_sec: float = 20) -> "Agent":
        a = cls(st["id"], StrategyParams.from_dict(st["params"]), risk_cfg, st["start_cash"], costs,
                st.get("generation", 0), st.get("parent", ""), entry_wait_sec, st.get("created_ts", 0))
        a.cash = st["cash"]
        for p in st.get("positions", []):
            a.positions[p["symbol"]] = Position(**p)
        for k, v in st.get("stats", {}).items():
            setattr(a, k, v)
        a.risk.load(st.get("risk", {}))
        a.closed = st.get("closed", [])
        return a
