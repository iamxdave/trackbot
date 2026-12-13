"""Kontrolery trybów: arena (kilka botów na niby + ewolucja na żywo) i live (prawdziwe pieniądze)."""
from __future__ import annotations

import json
import logging
import random

from trackbot.agent import Agent
from trackbot.config import DATA_DIR
from trackbot.core.models import now_ms
from trackbot.evolution import load_population
from trackbot.exchanges.ccxt_broker import CcxtBroker
from trackbot.executors import LiveExecutor
from trackbot.strategy.params import StrategyParams

log = logging.getLogger("arena")


def _write_json(path, data) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    tmp.replace(path)


class ArenaController:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.path = DATA_DIR / "arena_state.json"
        self.generation = 0
        self.counter = 0
        self.last_evolve = now_ms()

    def _new_agent(self, params: StrategyParams, parent: str = "") -> Agent:
        self.counter += 1
        a = self.cfg["arena"]
        return Agent(f"g{self.generation}-b{self.counter}", params, self.cfg["risk"]["paper"], float(a["start_cash"]),
                     self.cfg["costs"], self.generation, parent, a["entry_wait_sec"], now_ms())

    def build_agents(self) -> list[Agent]:
        a = self.cfg["arena"]
        if self.path.exists():
            st = json.loads(self.path.read_text(encoding="utf-8"))
            self.generation, self.counter, self.last_evolve = st["generation"], st["counter"], st["last_evolve"]
            agents = [Agent.from_state(s, self.cfg["risk"]["paper"], self.cfg["costs"], a["entry_wait_sec"])
                      for s in st["agents"]]
            log.info("Wczytano arenę: %d botów, pokolenie %d", len(agents), self.generation)
            return agents
        genomes = load_population()
        profiles = a.get("risk_profiles") or []
        agents = []
        for i in range(int(a["agents"])):
            params = StrategyParams.from_dict(genomes[i % len(genomes)]["params"]) if genomes else StrategyParams()
            if i < len(profiles):
                params.risk_per_trade = float(profiles[i])
            agents.append(self._new_agent(params, "population" if genomes else "default"))
        log.info("Nowa arena: %d botów (%s)", len(agents), "z ewolucji" if genomes else "parametry domyślne")
        return agents

    async def setup(self, engine) -> None:
        return None

    def save(self, engine) -> None:
        _write_json(self.path, {"generation": self.generation, "counter": self.counter,
                                "last_evolve": self.last_evolve, "agents": [a.to_state() for a in engine.agents]})

    async def tick(self, engine) -> None:
        if now_ms() - self.last_evolve >= float(self.cfg["arena"]["evolve_every_hours"]) * 3_600_000:
            self.evolve(engine)

    def evolve(self, engine) -> None:
        """Najgorsze boty odpadają, zastępują je potomkowie najlepszych."""
        a, ev = self.cfg["arena"], self.cfg["evolution"]
        self.last_evolve = now_ms()
        ranked = engine.leaderboard()
        if len(ranked) < 3 or ranked[0].trades < int(a["min_trades_for_ranking"]):
            engine.add_event("evolve", "", "Za mało transakcji do oceny – ewolucja pominięta")
            return
        self.generation += 1
        rng = random.Random()
        parents = ranked[:2]
        replaced = []
        for loser in ranked[-int(a["replace_worst"]):]:
            for sym in list(loser.positions):
                intent = loser.force_exit(sym, "ewolucja")
                if intent:
                    bid, ask = engine.states[sym].bid_ask()
                    engine.executor.submit(loser, intent, bid, ask, now_ms())
            child = self._new_agent(parents[0].params.crossover(parents[1].params, rng)
                                    .mutate(rng, ev["mutation_rate"], ev["mutation_sigma"]), parent=parents[0].id)
            engine.agents[engine.agents.index(loser)] = child
            replaced.append(f"{loser.id}({loser.metrics()['return_pct']:+.2f}%) -> {child.id}")
        engine.add_event("evolve", "", f"Pokolenie {self.generation}: " + ", ".join(replaced), notify=True)
        self.save(engine)


class LiveController:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.path = DATA_DIR / "live_state.json"
        lc = cfg["live"]
        s = cfg["secrets"]
        self.broker = CcxtBroker(lc["exchange"], s["exchange_key"], s["exchange_secret"], bool(lc["testnet"]),
                                 float(cfg["costs"]["fee_rate"]))
        self.fresh = not self.path.exists()

    def build_agents(self) -> list[Agent]:
        risk = self.cfg["risk"]["live"]
        if not self.fresh:
            st = json.loads(self.path.read_text(encoding="utf-8"))
            return [Agent.from_state(st, risk, self.cfg["costs"], self.cfg["arena"]["entry_wait_sec"])]
        genomes = load_population()
        params = StrategyParams()
        if self.cfg["live"]["agent"] == "best" and genomes:
            params = StrategyParams.from_dict(genomes[0]["params"])
        return [Agent("live", params, risk, 0.0, self.cfg["costs"], entry_wait_sec=self.cfg["arena"]["entry_wait_sec"],
                      created_ts=now_ms())]

    async def setup(self, engine) -> None:
        await self.broker.start()
        engine.executor = LiveExecutor(engine, self.broker)
        agent = engine.agents[0]
        quote = self.broker.base_quote(engine.symbols[0])[1]
        free = await self.broker.free_balance(quote)
        cap = float(self.cfg["live"]["max_capital_usdt"])
        if self.fresh:
            budget = min(free, cap)
            agent.cash = agent.start_cash = agent.peak_equity = budget
        else:
            agent.cash = min(agent.cash, free)
            for sym in list(agent.positions):
                base = self.broker.base_quote(sym)[0]
                have = await self.broker.free_balance(base)
                if have < agent.positions[sym].qty * 0.5:
                    engine.add_event("error", sym, f"Pozycja z pliku stanu nie istnieje na giełdzie ({have}) – usuwam",
                                     notify=True)
                    agent.positions.pop(sym)
        if agent.cash < agent.min_notional and not agent.positions:
            raise SystemExit(f"Za mało {quote} na koncie ({free:.2f}). Minimum: {agent.min_notional}")
        mode = "TESTNET" if self.cfg["live"]["testnet"] else "PRAWDZIWE PIENIĄDZE"
        engine.add_event("start", "", f"LIVE [{mode}] budżet {agent.cash:.2f} {quote}, ryzyko/transakcję max "
                         f"{self.cfg['risk']['live']['max_risk_per_trade'] * 100:.1f}%", notify=True)

    def save(self, engine) -> None:
        _write_json(self.path, engine.agents[0].to_state())

    async def tick(self, engine) -> None:
        if engine.kill_switch and self.cfg["live"]["close_on_kill_switch"]:
            agent = engine.agents[0]
            for sym in list(agent.positions):
                intent = agent.force_exit(sym, "kill_switch")
                if intent:
                    bid, ask = engine.states[sym].bid_ask()
                    engine.executor.submit(agent, intent, bid, ask, now_ms())
