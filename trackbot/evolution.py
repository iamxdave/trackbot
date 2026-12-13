"""Uczenie botów: algorytm ewolucyjny na danych historycznych.

Każdy bot to zestaw parametrów (genom). Najlepsze przeżywają, krzyżują się i mutują.
Ocena na danych treningowych, wybór końcowy na danych walidacyjnych (których bot nie widział),
żeby nie nagradzać botów, które tylko "zapamiętały" przeszłość.
"""
from __future__ import annotations

import json
import logging
import os
import random
import time
from concurrent.futures import ProcessPoolExecutor

from trackbot.backtest import evaluate, prepare_symbol
from trackbot.config import DATA_DIR
from trackbot.strategy.params import StrategyParams

log = logging.getLogger("evolution")

_PREPARED: list[dict] = []
_CFG: dict = {}


def _init_worker(cfg: dict, symbols: list[str]) -> None:
    global _PREPARED, _CFG
    _CFG = cfg
    _PREPARED = [prepare_symbol(s, float(cfg["evolution"]["train_fraction"])) for s in symbols]


def _eval_task(args: tuple[dict, str]) -> dict:
    params_dict, segment = args
    return evaluate(StrategyParams.from_dict(params_dict), _CFG, _PREPARED, segment)


def population_path():
    return DATA_DIR / "population.json"


def load_population() -> list[dict]:
    path = population_path()
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("genomes", [])


def _tournament(scored: list[tuple[StrategyParams, dict]], k: int, rng: random.Random) -> StrategyParams:
    picks = rng.sample(scored, min(k, len(scored)))
    return max(picks, key=lambda x: x[1]["fitness"])[0]


def evolve(cfg: dict, symbols: list[str], generations: int, population: int, workers: int) -> list[dict]:
    ev = cfg["evolution"]
    rng = random.Random(ev["seed"])
    workers = workers or max(1, (os.cpu_count() or 2) - 1)
    for s in symbols:
        prepare_symbol(s)  # policz i zapisz cechy raz, procesy robocze tylko je wczytają

    pop = [StrategyParams()]
    pop += [StrategyParams(risk_per_trade=r) for r in cfg["arena"]["risk_profiles"]]
    pop += [StrategyParams.from_dict(g["params"]) for g in load_population()[: population // 3]]
    while len(pop) < population:
        pop.append(StrategyParams.random(rng))
    pop = pop[:population]

    cache: dict[tuple, dict] = {}
    pool = ProcessPoolExecutor(workers, initializer=_init_worker, initargs=(cfg, symbols)) if workers > 1 else None
    if pool is None:
        _init_worker(cfg, symbols)

    def run(items: list[StrategyParams], segment: str) -> list[dict]:
        todo = [p for p in items if (p.key(), segment) not in cache]
        args = [(p.to_dict(), segment) for p in todo]
        results = list(pool.map(_eval_task, args)) if pool else [_eval_task(a) for a in args]
        for p, r in zip(todo, results):
            cache[(p.key(), segment)] = r
        return [cache[(p.key(), segment)] for p in items]

    try:
        log.info("Ewolucja: %d pokoleń x %d botów, symbole %s, procesy: %d", generations, population, symbols, workers)
        t_start = time.time()
        for gen in range(generations):
            t0 = time.time()
            scored = sorted(zip(pop, run(pop, "train")), key=lambda x: x[1]["fitness"], reverse=True)
            best = scored[0][1]
            eta = (time.time() - t_start) / (gen + 1) * (generations - gen - 1) / 60
            log.info("Pokolenie %2d | najlepszy fitness %+.4f | zwrot %+.2f%% | DD %.2f%% | transakcje %d | %.1fs "
                     "| zostało ~%.0f min",
                     gen + 1, best["fitness"], best["return_pct"], best["max_dd_pct"], best["trades"], time.time() - t0,
                     eta)
            if gen == generations - 1:
                break
            nxt = [p for p, _ in scored[: ev["elite"]]]
            while len(nxt) < population:
                a = _tournament(scored, ev["tournament"], rng)
                b = _tournament(scored, ev["tournament"], rng)
                nxt.append(a.crossover(b, rng).mutate(rng, ev["mutation_rate"], ev["mutation_sigma"]))
            pop = nxt

        top = [p for p, _ in scored[: max(10, ev["elite"] * 2)]]
        val = run(top, "val")
        final = []
        for p, v in zip(top, val):
            t = cache[(p.key(), "train")]
            final.append({"params": p.to_dict(), "train": t, "val": v,
                          "score": 0.4 * t["fitness"] + 0.6 * v["fitness"]})
        final.sort(key=lambda g: g["score"], reverse=True)
    finally:
        if pool:
            pool.shutdown()

    population_path().write_text(json.dumps({"created": int(time.time()), "symbols": symbols, "genomes": final},
                                            indent=2), encoding="utf-8")
    write_report(final, symbols)
    return final


def write_report(final: list[dict], symbols: list[str]) -> None:
    lines = ["# Raport ewolucji", "", f"Symbole: {', '.join(symbols)}", "",
             "| # | Ryzyko/trans. | Trening zwrot % | Trening DD % | Walidacja zwrot % | Walidacja DD % | Transakcje (wal.) | Win rate (wal.) | Wynik |",
             "|---|---|---|---|---|---|---|---|---|"]
    for i, g in enumerate(final, 1):
        t, v = g["train"], g["val"]
        lines.append(f"| {i} | {g['params']['risk_per_trade'] * 100:.2f}% | {t['return_pct']:+.2f} | {t['max_dd_pct']:.2f} | "
                     f"{v['return_pct']:+.2f} | {v['max_dd_pct']:.2f} | {v['trades']} | {v['win_rate']:.0f}% | {g['score']:+.4f} |")
    lines += ["", "Kolumna *Walidacja* = dane, których bot nie widział podczas nauki. Tylko ona się liczy.",
              "Jeśli trening >> walidacja, bot się przeuczył (overfitting).", ""]
    path = DATA_DIR / "reports" / f"evolution_{time.strftime('%Y%m%d_%H%M%S')}.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    log.info("Raport: %s", path)
