"""Badanie strategii według protokołu z docs/09_PROTOKOL_TESTOW.md.

Rodziny strategii: trend (wybicia z kanału), revert (powrót do średniej w trendzie, wysoki % wygranych).
Etapy:
- wfo:     walk-forward na DEV (nauka do początku półrocza, test na tym półroczu) – kryterium K1;
           boty z każdego półrocza zapisywane do data/research/wfo_<rodzina>.json
- sizing:  test wielkości pozycji (stałe / Kelly / wg obsunięcia, dźwignia) na okresach testowych walk-forward
- final:   nauka na całym DEV, zapis kandydatów do data/<rodzina>_population.json
- holdout: jednorazowa ocena kandydata na danych odłożonych (K2–K6), max 3 próby łącznie, każda zapisana
"""
from __future__ import annotations

import dataclasses
import json
import logging
import os
import random
import statistics
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone

import numpy as np

from trackbot.bars import DAY_MS, BarCosts, SymbolBars, buy_and_hold, daily_equity, run_trend
from trackbot.config import DATA_DIR
from trackbot.sizing import Sizing
from trackbot.strategy.revert import RevertParams
from trackbot.strategy.trend import TrendParams

log = logging.getLogger("research")
YEAR_MS = 365.25 * DAY_MS
FAMILIES = {"trend": TrendParams, "revert": RevertParams}
SWITCHES = ("tf_idx", "long_on", "short_on")   # przełączniki – nie zmieniamy ich w teście odporności

_BARS: dict[str, SymbolBars] = {}
_RC: dict = {}


def ts(s: str) -> int:
    return int(datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)


def day(ms: int) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ms / 1000))


def costs_of(rc: dict, k: float = 1.0) -> BarCosts:
    c = rc["costs"]
    return BarCosts(float(c["fee_rate"]), float(c["slippage_bps"]), float(c["half_spread_bps"])).scaled(k)


def population_path(family: str):
    return DATA_DIR / f"{family}_population.json"


def load_params(d: dict, family: str = "trend"):
    return FAMILIES[d.get("family", family)].from_dict(d.get("params", d))


def _init(rc: dict, symbols: list[str]) -> None:
    global _RC
    _RC = rc
    for s in symbols:
        if s not in _BARS:
            _BARS[s] = SymbolBars.load(s, rc["interval"], rc["market"])


def run_symbol(sym: str, p, t0: int, t1: int, costs: BarCosts | None = None, sizing: Sizing | None = None,
               start_cash: float | None = None) -> dict:
    sb = _BARS[sym]
    if sizing is None:
        sizing = Sizing(risk=float(_RC["risk_per_trade"]), max_leverage=float(_RC["max_leverage"]))
    return run_trend(sb, p, sb.index(t0), sb.index(t1), costs or costs_of(_RC),
                     float(start_cash if start_cash is not None else _RC["start_cash"]), sizing=sizing)


def sharpe(r: dict, t0: int, t1: int) -> float:
    """Roczny współczynnik Sharpe'a z dziennych zmian kapitału (nie zależy od wielkości pozycji)."""
    days = np.arange(t0 // DAY_MS, (t1 - 1) // DAY_MS + 2, dtype=np.int64) * DAY_MS
    eq = daily_equity(r["marks"], days)
    eq[-1] = eq[0] * (1 + r["return"])
    d = np.diff(eq) / eq[:-1]
    sd = float(np.std(d))
    return float(np.mean(d)) / sd * np.sqrt(365) if sd > 0 else 0.0


def fitness(results: list[dict], t0: int, t1: int, min_tpy: float, min_win: float = 0.0) -> float:
    """Średnio na monetę: Sharpe (kary: brak transakcji, za niski % wygranych), minus 0,5 × rozrzut między
    monetami – nagradza strategie, które działają na wszystkich monetach, a nie na jednej."""
    years = (t1 - t0) / YEAR_MS
    scores = []
    for r in results:
        s = sharpe(r, t0, t1)
        tpy = r["trades"] / years
        if tpy < min_tpy:
            s -= 1.0 * (1 - tpy / min_tpy)
        if min_win > 0 and r["trades"]:
            wr = r["wins"] / r["trades"]
            if wr < min_win:
                s -= 10.0 * (min_win - wr)
        scores.append(s)
    return statistics.mean(scores) - (0.5 * statistics.pstdev(scores) if len(scores) > 1 else 0.0)


def _eval_task(args: tuple) -> dict:
    family, pdict, symbols, t0, t1 = args
    p = FAMILIES[family].from_dict(pdict)
    res = [run_symbol(s, p, t0, t1) for s in symbols]
    n = sum(r["trades"] for r in res)
    return {"fitness": fitness(res, t0, t1, float(_RC["min_trades_per_year"]), float(_RC.get("min_win_rate", 0))),
            "return": statistics.mean(r["return"] for r in res), "max_dd": max(r["max_dd"] for r in res),
            "trades": n, "win_rate": sum(r["wins"] for r in res) / n if n else 0.0}


def seeds(family: str) -> list:
    """Klasyczne ustawienia jako punkt startu (nie pochodzą z danych)."""
    if family == "revert":
        return [RevertParams(),
                RevertParams(tf_idx=1.5, trend_n=200, mean_n=5, rsi_n=2, rsi_low=10, rsi_exit=70, dev_atr=0.0),
                RevertParams(tf_idx=2.5, trend_n=100, mean_n=10, rsi_n=3, rsi_low=20, rsi_exit=60, dev_atr=0.5),
                RevertParams(tf_idx=0.5, trend_n=400, mean_n=20, rsi_n=4, rsi_low=15, rsi_exit=65, dev_atr=1.5,
                             max_hold=48)]
    return [
        TrendParams(),
        TrendParams(tf_idx=2.5, entry_n=20, exit_n=10, trend_n=50, er_min=0.0, flow_min=0.4, stop_atr=2.0, trail_atr=4.0),
        TrendParams(tf_idx=2.5, entry_n=55, exit_n=20, trend_n=100, er_min=0.0, flow_min=0.4, stop_atr=3.0, trail_atr=5.0),
        TrendParams(tf_idx=1.5, entry_n=100, exit_n=50, trend_n=400, er_min=0.1, flow_min=0.4, stop_atr=4.0, trail_atr=6.0),
        TrendParams(tf_idx=0.5, entry_n=96, exit_n=48, trend_n=400, er_min=0.2, flow_min=0.45, stop_atr=4.0, trail_atr=6.0),
    ]


class Evaluator:
    def __init__(self, rc: dict, symbols: list[str], workers: int):
        self.symbols = symbols
        self.family = rc.get("family", "trend")
        self.cache: dict[tuple, dict] = {}
        self.pool = ProcessPoolExecutor(workers, initializer=_init, initargs=(rc, symbols)) if workers > 1 else None
        if self.pool is None:
            _init(rc, symbols)

    def __call__(self, items: list, t0: int, t1: int) -> list[dict]:
        todo = [p for p in items if (p.key(), t0, t1) not in self.cache]
        uniq = list({p.key(): p for p in todo}.values())
        args = [(self.family, p.to_dict(), self.symbols, t0, t1) for p in uniq]
        out = list(self.pool.map(_eval_task, args)) if self.pool else [_eval_task(a) for a in args]
        for p, r in zip(uniq, out):
            self.cache[(p.key(), t0, t1)] = r
        return [self.cache[(p.key(), t0, t1)] for p in items]

    def close(self) -> None:
        if self.pool:
            self.pool.shutdown()


def perturb(p, rng: random.Random, pct: float = 0.2):
    d = p.to_dict()
    for k in p.SPACE:
        if k in SWITCHES:
            continue
        d[k] = d[k] * rng.uniform(1 - pct, 1 + pct)
    return type(p).from_dict(d)


def ga(ev: Evaluator, rc: dict, t0: int, t1: int, seed: int, label: str) -> list[dict]:
    """Ewolucja na [t0, split), wybór z top 10 na [split, t1) – ta sama procedura w walk-forward i na końcu."""
    cls = FAMILIES[rc.get("family", "trend")]
    rng = random.Random(seed)
    split = t0 + int((t1 - t0) * (1 - float(rc["inner_val_fraction"])))
    n, gens = int(rc["population"]), int(rc["generations"])
    pop = seeds(cls.family)
    while len(pop) < n:
        pop.append(cls.random(rng))
    t_start = time.time()
    for gen in range(gens):
        scored = sorted(zip(pop, ev(pop, t0, split)), key=lambda x: x[1]["fitness"], reverse=True)
        b = scored[0][1]
        if gen % 5 == 4 or gen == gens - 1:
            log.info("[%s] pokolenie %2d/%d | fitness %+.3f | zwrot %+.1f%% | DD %.1f%% | transakcje %d | wygrane %.0f%% "
                     "| %.0fs", label, gen + 1, gens, b["fitness"], b["return"] * 100, b["max_dd"] * 100, b["trades"],
                     b["win_rate"] * 100, time.time() - t_start)
        if gen == gens - 1:
            break
        nxt = [p for p, _ in scored[: int(rc["elite"])]]
        while len(nxt) < n:
            a = max(rng.sample(scored, int(rc["tournament"])), key=lambda x: x[1]["fitness"])[0]
            c = max(rng.sample(scored, int(rc["tournament"])), key=lambda x: x[1]["fitness"])[0]
            nxt.append(a.crossover(c, rng).mutate(rng, float(rc["mutation_rate"]), float(rc["mutation_sigma"])))
        pop = nxt
    top = [p for p, _ in scored[:10]]
    tr = ev(top, t0, split)
    # wybór odpornego kandydata: liczy się średnia z kandydata i 8 jego "sąsiadów" (parametry ±20%) na walidacji,
    # a nie pojedynczy szczyt, który mógł wyjść przypadkiem
    prng = random.Random(seed + 1)
    neigh = [[p] + [perturb(p, prng) for _ in range(8)] for p in top]
    flat = ev([q for group in neigh for q in group], split, t1)
    va = []
    for i, p in enumerate(top):
        group = flat[i * 9:(i + 1) * 9]
        va.append(dict(group[0], robust=statistics.mean(g["fitness"] for g in group)))
    final = [{"family": cls.family, "params": p.to_dict(), "train": a, "val": b,
              "score": 0.4 * a["fitness"] + 0.6 * b["robust"]} for p, a, b in zip(top, tr, va)]
    final.sort(key=lambda g: g["score"], reverse=True)
    return final


# ---------------------------------------------------------------- ocena portfela

def portfolio(p, symbols: list[str], t0: int, t1: int, costs: BarCosts | None = None,
              sizing: Sizing | None = None) -> dict:
    res = [run_symbol(s, p, t0, t1, costs, sizing) for s in symbols]
    days = np.arange(t0 // DAY_MS, (t1 - 1) // DAY_MS + 1, dtype=np.int64) * DAY_MS
    cash = float(_RC["start_cash"])
    curve = np.mean([daily_equity(r["marks"], days) / cash for r in res], axis=0)
    curve[-1] = 1 + statistics.mean(r["return"] for r in res)
    peak = np.maximum.accumulate(curve)
    trades = [tr for r in res for tr in r["trade_list"]]
    gp = sum(tr[3] for tr in trades if tr[3] > 0)
    gl = -sum(tr[3] for tr in trades if tr[3] <= 0)
    return {
        "return": statistics.mean(r["return"] for r in res), "max_dd": float(np.max(1 - curve / peak)),
        "pf": gp / gl if gl > 0 else float("inf"), "trades": len(trades), "per_symbol": res,
        "trade_rets": [tr[4] for tr in trades], "trade_list": trades, "curve": curve,
        "win_rate": sum(1 for tr in trades if tr[3] > 0) / len(trades) if trades else 0.0,
        "bh": statistics.mean(buy_and_hold(_BARS[s], _BARS[s].index(t0), _BARS[s].index(t1)) for s in symbols),
    }


def curve_stats(curve: np.ndarray) -> dict:
    """Statystyki z dziennej krzywej kapitału portfela (1.0 = start)."""
    days = len(curve) - 1
    total = curve[-1] / curve[0] - 1
    peak = np.maximum.accumulate(curve)
    w = 61
    two = curve[w:] / curve[:-w] - 1 if len(curve) > w else np.array([total])
    return {
        "total": total, "max_dd": float(np.max(1 - curve / peak)), "min_equity": float(curve.min() / curve[0]),
        "daily_geo": (curve[-1] / curve[0]) ** (1 / max(days, 1)) - 1 if curve[-1] > 0 else -1.0,
        "monthly_geo": (curve[-1] / curve[0]) ** (30.44 / max(days, 1)) - 1 if curve[-1] > 0 else -1.0,
        "two_month_median": float(np.median(two)), "p_two_month_25": float(np.mean(two >= 0.25)),
        "p_two_month_loss": float(np.mean(two < 0)), "p_two_month_half": float(np.mean(two <= -0.5)),
    }


def bootstrap_p(rets: list[float], n: int = 10_000, seed: int = 1) -> float:
    if len(rets) < 2:
        return 1.0
    a = np.asarray(rets)
    rng = np.random.default_rng(seed)
    means = a[rng.integers(0, len(a), size=(n, len(a)))].mean(axis=1)
    return float(np.mean(means <= 0))


def _pct(x: float) -> str:
    return f"{x * 100:+.1f}%"


# ---------------------------------------------------------------- etapy

def _wfo_path(family: str):
    return DATA_DIR / "research" / f"wfo_{family}.json"


def stage_wfo(ev: Evaluator, rc: dict) -> tuple[dict, list[str]]:
    family = rc.get("family", "trend")
    syms = rc["dev_symbols"]
    bounds = [ts(b) for b in rc["wfo_bounds"]]
    start = ts(rc["dev_start"])
    folds, all_trades, saved = [], [], []
    lines = [f"## K1: walk-forward na DEV (rodzina {family})", "",
             "Każde półrocze: nauka od " + rc["dev_start"] + " do początku półrocza, potem test na półroczu, którego "
             "bot nie widział.", "",
             "| Półrocze testowe | Strategia (nauczona przed półroczem) | Zwrot (śr. 3 monet) | Kupno i trzymanie | "
             "DD | Transakcje | Wygrane | L/S |", "|---|---|---|---|---|---|---|---|"]
    for k in range(len(bounds) - 1):
        best = load_params(ga(ev, rc, start, bounds[k], int(rc["seed"]) + k, f"WFO {family} {day(bounds[k])}")[0])
        r = portfolio(best, syms, bounds[k], bounds[k + 1])
        folds.append(r["return"])
        all_trades += r["trade_list"]
        saved.append({"family": family, "params": best.to_dict(), "test": [day(bounds[k]), day(bounds[k + 1])]})
        ls = f"{sum(x['longs'] for x in r['per_symbol'])}/{sum(x['shorts'] for x in r['per_symbol'])}"
        lines.append(f"| {day(bounds[k])} – {day(bounds[k + 1] - 1)} | {best.describe()} | {_pct(r['return'])} | "
                     f"{_pct(r['bh'])} | {r['max_dd'] * 100:.1f}% | {r['trades']} | {r['win_rate'] * 100:.0f}% | {ls} |")
        log.info("WFO %s %s: zwrot %s, wygrane %.0f%%, transakcje %d", family, day(bounds[k]), _pct(r["return"]),
                 r["win_rate"] * 100, r["trades"])
    _wfo_path(family).parent.mkdir(parents=True, exist_ok=True)
    _wfo_path(family).write_text(json.dumps(saved, indent=2), encoding="utf-8")
    gp = sum(t[3] for t in all_trades if t[3] > 0)
    gl = -sum(t[3] for t in all_trades if t[3] <= 0)
    pf = gp / gl if gl > 0 else float("inf")
    total = sum(folds)
    positive = sum(1 for f in folds if f > 0)
    wr = sum(1 for t in all_trades if t[3] > 0) / len(all_trades) if all_trades else 0.0
    ok = total > 0 and pf >= 1.15 and positive >= 3
    lines += ["", f"Suma zwrotów półroczy: **{_pct(total)}**, profit factor **{pf:.2f}**, wygrane **{wr * 100:.0f}%**, "
              f"półrocza na plus: **{positive}/{len(folds)}** → K1 **{'SPEŁNIONE' if ok else 'NIESPEŁNIONE'}**", ""]
    return {"ok": ok, "total": total, "pf": pf, "positive": positive, "folds": folds, "win_rate": wr}, lines


def sizing_grid() -> list[Sizing]:
    g = [Sizing("fixed", risk=r, max_leverage=lev) for r in (0.005, 0.01, 0.02, 0.03, 0.05, 0.08) for lev in (1, 3, 5)]
    g += [Sizing("kelly", risk=0.01, risk_min=0.005, risk_max=rm, kelly_frac=kf, max_leverage=lev)
          for kf in (0.25, 0.5, 1.0) for rm in (0.03, 0.05, 0.10) for lev in (3, 5)]
    g += [Sizing("dd", risk_min=0.005, risk_max=rm, dd_max=dm, max_leverage=lev)
          for rm in (0.02, 0.04, 0.08) for dm in (0.2, 0.4) for lev in (3, 5)]
    return g


def oos_curve(family: str, rc: dict, sizing: Sizing, symbols: list[str] | None = None) -> tuple[np.ndarray, list]:
    """Okresy testowe walk-forward połączone w jedną krzywą (każde półrocze gra bot nauczony przed nim)."""
    folds = json.loads(_wfo_path(family).read_text(encoding="utf-8"))
    symbols = symbols or rc["dev_symbols"]
    t_first, t_last = ts(folds[0]["test"][0]), ts(folds[-1]["test"][1])
    days = np.arange(t_first // DAY_MS, (t_last - 1) // DAY_MS + 1, dtype=np.int64) * DAY_MS
    curves, trades = [], []
    for s in symbols:
        eq, marks = float(rc["start_cash"]), []
        for f in folds:
            r = run_symbol(s, load_params(f), ts(f["test"][0]), ts(f["test"][1]), sizing=sizing, start_cash=eq)
            marks += r["marks"]
            trades += r["trade_list"]
            eq = eq * (1 + r["return"])
            marks.append((ts(f["test"][1]) - 1, eq))
        curves.append(daily_equity(marks, days) / float(rc["start_cash"]))
    return np.mean(curves, axis=0), trades


def stage_sizing(rc: dict) -> tuple[Sizing, list[str]]:
    family = rc.get("family", "trend")
    if not _wfo_path(family).exists():
        raise SystemExit(f"Brak {_wfo_path(family)} – uruchom najpierw: research --family {family} --stage wfo")
    _init(rc, rc["dev_symbols"])
    rows = []
    for sz in sizing_grid():
        curve, trades = oos_curve(family, rc, sz)
        st = curve_stats(curve)
        st["win_rate"] = sum(1 for t in trades if t[3] > 0) / len(trades) if trades else 0.0
        rows.append((sz, st))
    ok = [x for x in rows if x[1]["max_dd"] <= 0.40 and x[1]["min_equity"] >= 0.5]
    best = max(ok, key=lambda x: x[1]["two_month_median"]) if ok else min(rows, key=lambda x: x[1]["max_dd"])
    rows.sort(key=lambda x: x[1]["two_month_median"], reverse=True)
    lines = [f"## Wielkość pozycji (rodzina {family}) – okresy testowe walk-forward 2023–2024, portfel BTC/ETH/SOL", "",
             "Reguła wyboru (ustalona przed testem): najwyższa mediana zwrotu 2-miesięcznego przy max DD ≤ 40% "
             "i kapitale nigdy poniżej 50%.", "",
             "| Wielkość pozycji | Zwrot 2 lata | Śr. miesięcznie | Śr. dziennie | Max DD | Mediana 2 mies. | "
             "Szansa +25% / 2 mies. | Szansa straty / 2 mies. |", "|---|---|---|---|---|---|---|---|"]
    for sz, st in rows[:25]:
        mark = " **← wybrane**" if sz == best[0] else (" (DD > 40%)" if st["max_dd"] > 0.4 else "")
        lines.append(f"| {sz.label()}{mark} | {_pct(st['total'])} | {_pct(st['monthly_geo'])} | "
                     f"{st['daily_geo'] * 100:+.3f}% | {st['max_dd'] * 100:.0f}% | {_pct(st['two_month_median'])} | "
                     f"{st['p_two_month_25'] * 100:.0f}% | {st['p_two_month_loss'] * 100:.0f}% |")
    lines += ["", f"Pokazano 25 najlepszych z {len(rows)} wariantów.", ""]
    out = DATA_DIR / "research" / f"sizing_{family}.json"
    out.write_text(json.dumps({"chosen": best[0].to_dict(), "stats": best[1],
                               "all": [{"sizing": s.to_dict(), "stats": st} for s, st in rows]}, indent=1),
                   encoding="utf-8")
    return best[0], lines


def stage_final(ev: Evaluator, rc: dict) -> tuple[list[dict], list[str]]:
    family = rc.get("family", "trend")
    start, end = ts(rc["dev_start"]), ts(rc["dev_end"])
    seed_off = 100 if family == "trend" else 200
    final = ga(ev, rc, start, end, int(rc["seed"]) + seed_off, f"FINAL {family}")
    population_path(family).write_text(json.dumps({"created": int(time.time()), "family": family,
                                                   "symbols": rc["dev_symbols"], "dev": [rc["dev_start"], rc["dev_end"]],
                                                   "genomes": final}, indent=2), encoding="utf-8")
    best = load_params(final[0])
    r = portfolio(best, rc["dev_symbols"], start, end)
    lines = [f"## Kandydat {family} (nauka na całym DEV)", "", f"`{best.describe()}`", "",
             f"Na DEV (dane nauki, nie liczy się jako dowód): zwrot {_pct(r['return'])}, DD {r['max_dd'] * 100:.1f}%, "
             f"PF {r['pf']:.2f}, wygrane {r['win_rate'] * 100:.0f}%, transakcje {r['trades']}, "
             f"kupno i trzymanie {_pct(r['bh'])}.", ""]
    return final, lines


def _looks_path():
    return DATA_DIR / "research" / "holdout_looks.json"


def stage_holdout(rc: dict, note: str, force: bool = False, sizing: Sizing | None = None) -> tuple[dict, list[str]]:
    family = rc.get("family", "trend")
    path = population_path(family)
    if not path.exists():
        raise SystemExit(f"Brak {path} – uruchom najpierw: research --family {family} --stage final")
    looks_p = _looks_path()
    looks_p.parent.mkdir(parents=True, exist_ok=True)
    looks = json.loads(looks_p.read_text(encoding="utf-8")) if looks_p.exists() else []
    if len(looks) >= int(rc["max_holdout_looks"]) and not force:
        raise SystemExit(f"Wykorzystano już {len(looks)} z {rc['max_holdout_looks']} prób na danych odłożonych "
                         "(protokół). Kolejna próba byłaby dopasowywaniem do holdoutu.")
    best = load_params(json.loads(path.read_text(encoding="utf-8"))["genomes"][0], family)
    fresh = rc.get("fresh_symbols", [])
    _init(rc, rc["dev_symbols"] + rc["holdout_symbols"] + fresh)
    h0, h1 = ts(rc["dev_end"]), max(int(_BARS[s].t[-1]) for s in rc["dev_symbols"]) + 1
    m0 = ts(rc["dev_start"])

    a = portfolio(best, rc["dev_symbols"], h0, h1, sizing=sizing)
    k2 = a["return"] > 0 and a["pf"] >= 1.2 and a["trades"] >= 50 and a["max_dd"] < 0.25
    coins = [(s, portfolio(best, [s], m0, h1)) for s in rc["holdout_symbols"]]
    avg_c = statistics.mean(r["return"] for _, r in coins)
    pos_c = sum(1 for _, r in coins if r["return"] > 0)
    k3 = avg_c > 0 and pos_c >= 5
    base = portfolio(best, rc["dev_symbols"], h0, h1)
    pooled = base["trade_rets"] + [x for _, r in coins for x in r["trade_rets"]]
    p_boot = bootstrap_p(pooled)
    k4 = p_boot < 0.05
    a2 = portfolio(best, rc["dev_symbols"], h0, h1, costs_of(rc, 2.0), sizing=sizing)
    k5 = a2["return"] >= 0
    rng = random.Random(123)
    pert = [portfolio(perturb(best, rng), rc["dev_symbols"], h0, h1)["return"] for _ in range(30)]
    share = sum(1 for x in pert if x > 0) / len(pert)
    k6 = share >= 0.75

    res = {"K2": k2, "K3": k3, "K4": k4, "K5": k5, "K6": k6}
    looks.append({"ts": int(time.time()), "note": note, "forced": force, "family": family, "params": best.to_dict(),
                  "sizing": sizing.to_dict() if sizing else None, "result": res, "holdout_return": a["return"],
                  "coins_avg": avg_c})
    looks_p.write_text(json.dumps(looks, indent=2), encoding="utf-8")

    yn = lambda b: "SPEŁNIONE" if b else "NIESPEŁNIONE"  # noqa: E731
    forced = " – **PONAD LIMIT PRÓB (--force): wynik niewiarygodny**" if force and len(looks) > int(
        rc["max_holdout_looks"]) else ""
    sz = sizing.label() if sizing else f"stałe {float(rc['risk_per_trade']) * 100:g}%, bez dźwigni"
    st = curve_stats(a["curve"])
    lines = [f"## Ocena na danych odłożonych (próba {len(looks)} z {rc['max_holdout_looks']}: {note}){forced}", "",
             f"Strategia: `{best.describe()}`", "", f"Wielkość pozycji: {sz}", "",
             f"### K2: HOLDOUT-CZAS {day(h0)} – {day(h1 - 1)}, BTC/ETH/SOL", "",
             "| Moneta | Zwrot | Max DD | Transakcje | Wygrane | Long/Short | Kupno i trzymanie |",
             "|---|---|---|---|---|---|---|"]
    for r in a["per_symbol"]:
        sb = _BARS[r["symbol"]]
        lines.append(f"| {r['symbol']} | {_pct(r['return'])} | {r['max_dd'] * 100:.1f}% | {r['trades']} | "
                     f"{r['wins'] / max(1, r['trades']) * 100:.0f}% | {r['longs']}/{r['shorts']} | "
                     f"{_pct(buy_and_hold(sb, sb.index(h0), sb.index(h1)))} |")
    lines += ["", f"Portfel: zwrot **{_pct(a['return'])}**, max DD {a['max_dd'] * 100:.1f}%, profit factor "
              f"{a['pf']:.2f}, wygrane {a['win_rate'] * 100:.0f}%, transakcje {a['trades']} → K2 **{yn(k2)}**", "",
              f"Średnio miesięcznie {_pct(st['monthly_geo'])}, dziennie {st['daily_geo'] * 100:+.3f}%, mediana 2 mies. "
              f"{_pct(st['two_month_median'])}, szansa +25% w 2 mies. {st['p_two_month_25'] * 100:.0f}%, "
              f"szansa straty w 2 mies. {st['p_two_month_loss'] * 100:.0f}%", "",
              f"### K3: HOLDOUT-MONETY {day(m0)} – {day(h1 - 1)} (ryzyko stałe {float(rc['risk_per_trade']) * 100:g}%)",
              "", "| Moneta | Zwrot | Max DD | Transakcje | Wygrane | Kupno i trzymanie |", "|---|---|---|---|---|---|"]
    for s, r in coins:
        lines.append(f"| {s} | {_pct(r['return'])} | {r['max_dd'] * 100:.1f}% | {r['trades']} | "
                     f"{r['win_rate'] * 100:.0f}% | {_pct(r['bh'])} |")
    lines += ["", f"Średnio {_pct(avg_c)}, na plus {pos_c}/7 → K3 **{yn(k3)}**", "",
              "### K4: statystyka", "", f"Bootstrap {len(pooled)} transakcji: P(średnia ≤ 0) = **{p_boot:.3f}** → "
              f"K4 **{yn(k4)}**", "",
              "### K5–K6: odporność", "", f"Koszty ×2: zwrot HOLDOUT-CZAS {_pct(a2['return'])} → K5 **{yn(k5)}**", "",
              f"Parametry ±20% (30 wariantów, ryzyko stałe): na plus {share * 100:.0f}% (mediana "
              f"{_pct(statistics.median(pert))}, min {_pct(min(pert))}, max {_pct(max(pert))}) → K6 **{yn(k6)}**", ""]
    if fresh:
        fr = [(s, portfolio(best, [s], m0, h1)) for s in fresh]
        lines += ["### HOLDOUT-NOWE (informacyjnie, monety pobrane dopiero w rundzie 2)", "",
                  "| Moneta | Zwrot | Max DD | Transakcje | Wygrane | Kupno i trzymanie |", "|---|---|---|---|---|---|"]
        for s, r in fr:
            lines.append(f"| {s} | {_pct(r['return'])} | {r['max_dd'] * 100:.1f}% | {r['trades']} | "
                         f"{r['win_rate'] * 100:.0f}% | {_pct(r['bh'])} |")
        lines += ["", f"Średnio {_pct(statistics.mean(r['return'] for _, r in fr))}, na plus "
                  f"{sum(1 for _, r in fr if r['return'] > 0)}/{len(fr)}", ""]
    return res, lines


def write_report(sections: list[str], title: str) -> str:
    path = DATA_DIR / "reports" / f"research_{time.strftime('%Y%m%d_%H%M%S')}.md"
    path.write_text("\n".join([f"# {title}", "", "Protokół: docs/09_PROTOKOL_TESTOW.md", ""] + sections),
                    encoding="utf-8")
    log.info("Raport: %s", path)
    return str(path)


def run(cfg: dict, stage: str, holdout: bool, note: str, overrides: dict, force: bool = False,
        family: str = "trend", use_sizing: bool = False) -> str:
    rc = dict(cfg["research"])
    rc.update({k: v for k, v in overrides.items() if v is not None})
    rc["family"] = family
    rc.update(rc.get("family_overrides", {}).get(family, {}))
    workers = int(rc.get("workers") or 0) or max(1, (os.cpu_count() or 2) - 1)
    sections: list[str] = []
    t0 = time.time()
    if stage in ("wfo", "final", "all"):
        ev = Evaluator(rc, rc["dev_symbols"], workers)
        _init(rc, rc["dev_symbols"])
        try:
            if stage in ("wfo", "all"):
                sections += stage_wfo(ev, rc)[1]
            if stage in ("final", "all"):
                sections += stage_final(ev, rc)[1]
        finally:
            ev.close()
    if stage in ("sizing", "all"):
        sections += stage_sizing(rc)[1]
    if holdout:
        _init(rc, rc["dev_symbols"])
        sizing = None
        sp = DATA_DIR / "research" / f"sizing_{family}.json"
        if use_sizing:
            if not sp.exists():
                raise SystemExit("Brak wyboru wielkości pozycji – uruchom: research --stage sizing")
            sizing = Sizing(**json.loads(sp.read_text(encoding="utf-8"))["chosen"])
        sections += stage_holdout(rc, note, force, sizing)[1]
    sections.append(f"Czas: {(time.time() - t0) / 60:.1f} min")
    return write_report(sections, f"Badanie strategii {family} ({stage}{' + holdout' if holdout else ''})")
