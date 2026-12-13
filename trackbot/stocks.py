"""Runda 4 protokołu: momentum pojedynczych spółek S&P 500 (skład odtwarzany w czasie) i rotacja sektorów.

Reguły z literatury bez dostrajania (docs/09_PROTOKOL_TESTOW.md, runda 4). Kontrola błędu przetrwania: losowe spółki
z tej samej puli. python -m trackbot stocks
"""
from __future__ import annotations

import csv
import logging
import random
import re
import time
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html.parser import HTMLParser

import numpy as np
import requests

from trackbot.config import DATA_DIR
from trackbot.etf import load as etf_load

log = logging.getLogger("stocks")
DIR = DATA_DIR / "history" / "stocks"
UA = {"User-Agent": "trackbot-research/1.0 (personal research)"}
SECTORS = ["XLB", "XLE", "XLF", "XLI", "XLK", "XLP", "XLU", "XLV", "XLY"]
COST = 0.001
TOP_N, TOP_SECTORS, RANDOM_RUNS = 20, 3, 50
PERIODS = (("2000–2012", "2000-01-01", "2013-01-01"), ("2013–2026", "2013-01-01", None), ("całość", "2000-01-01", None))


# ---------------------------------------------------------------- skład indeksu w czasie

class _Tables(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tables, self.stack, self.cell, self.row = {}, [], None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self.stack.append(a.get("id") or f"t{len(self.tables)}")
            self.tables.setdefault(self.stack[-1], [])
        elif tag == "tr" and self.stack:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []

    def handle_endtag(self, tag):
        if tag == "table" and self.stack:
            self.stack.pop()
        elif tag in ("td", "th") and self.cell is not None:
            self.row.append(re.sub(r"\s+", " ", "".join(self.cell)).strip())
            self.cell = None
        elif tag == "tr" and self.row is not None and self.stack:
            self.tables[self.stack[-1]].append(self.row)
            self.row = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)


def _tables(url: str) -> dict[str, list[list[str]]]:
    p = _Tables()
    p.feed(requests.get(url, headers=UA, timeout=60).text)
    return p.tables


def _yahoo(t: str) -> str:
    return t.strip().replace(".", "-")


def membership() -> tuple[list[str], list[frozenset[str]]]:
    """(daty zmian rosnąco, skład obowiązujący od danej daty). Odtwarzane wstecz od dzisiejszego składu."""
    current = {_yahoo(r[0]) for r in _tables("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies")["constituents"][1:]}
    rows = _tables("https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_500")["changes"][2:]
    changes: dict[str, tuple[set, set]] = {}
    date = None
    ok = re.compile(r"^[A-Z][A-Z0-9.\-]{0,6}$")
    for r in rows:
        try:
            date = datetime.strptime(r[0], "%B %d, %Y").strftime("%Y-%m-%d")
            rest = r[1:]
        except (ValueError, IndexError):
            rest = r
        if date is None or len(rest) < 3:
            continue
        add, rem = rest[0], rest[2] if len(rest) >= 4 else ""
        a, b = changes.setdefault(date, (set(), set()))
        if ok.match(add):
            a.add(_yahoo(add))
        if ok.match(rem):
            b.add(_yahoo(rem))
    dates, snaps, cur = [], [], set(current)
    for d in sorted(changes, reverse=True):
        dates.append(d)
        snaps.append(frozenset(cur))
        add, rem = changes[d]
        cur = (cur - add) | rem
    dates.append("1900-01-01")
    snaps.append(frozenset(cur))
    return dates[::-1], snaps[::-1]


def members_at(dates: list[str], snaps: list[frozenset], d: str) -> frozenset:
    return snaps[max(0, bisect_right(dates, d) - 1)]


# ---------------------------------------------------------------- notowania

def _path(t: str):
    return DIR / f"{t.replace('^', '_')}.csv"


def _download_one(t: str) -> bool:
    if _path(t).exists():
        return True
    for attempt in range(4):
        try:
            r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{t}",
                             params={"period1": 883612800, "period2": int(time.time()), "interval": "1d"},
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
            if r.status_code == 404:
                return False
            if r.status_code == 429:
                time.sleep(5 * (attempt + 1))
                continue
            r.raise_for_status()
            res = (r.json()["chart"]["result"] or [None])[0]
            if not res or not res.get("timestamp"):
                return False
            off = int(res["meta"].get("gmtoffset", 0))
            adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or res["indicators"]["quote"][0]["close"]
            with open(_path(t), "w", newline="", encoding="utf-8") as fh:
                w = csv.writer(fh)
                w.writerow(["date", "adjclose"])
                for ts, a in zip(res["timestamp"], adj):
                    if a is not None and a > 0:
                        w.writerow([datetime.fromtimestamp(ts + off, tz=timezone.utc).strftime("%Y-%m-%d"), a])
            return True
        except (requests.RequestException, ValueError, KeyError):
            time.sleep(2 * (attempt + 1))
    return False


def download(tickers: list[str]) -> tuple[int, list[str]]:
    DIR.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(6) as ex:
        ok = list(ex.map(_download_one, tickers))
    missing = [t for t, o in zip(tickers, ok) if not o]
    log.info("Notowania: %d z %d spółek (brak: %d)", len(tickers) - len(missing), len(tickers), len(missing))
    return len(tickers) - len(missing), missing


def _load(t: str) -> dict[str, float]:
    if not _path(t).exists():
        return {}
    with open(_path(t), encoding="utf-8") as fh:
        return {r["date"]: float(r["adjclose"]) for r in csv.DictReader(fh)}


# ---------------------------------------------------------------- symulacja

class Panel:
    def __init__(self, tickers: list[str]):
        spy = _load("SPY")
        self.dates = sorted(d for d in spy if d >= "1998-01-01")
        self.di = {d: i for i, d in enumerate(self.dates)}
        n = len(self.dates)
        self.tickers = [t for t in tickers if _path(t).exists()]
        self.col = {t: j for j, t in enumerate(self.tickers)}
        self.P = np.full((n, len(self.tickers)), np.nan)
        for j, t in enumerate(self.tickers):
            s = _load(t)
            idx = [(self.di[d], v) for d, v in s.items() if d in self.di]
            if not idx:
                continue
            ii = np.array([a for a, _ in idx])
            self.P[ii, j] = [v for _, v in idx]
            last = ii.max()
            col = self.P[: last + 1, j]
            mask = np.isnan(col)
            if mask.any():  # uzupełnij luki w środku (do ostatniego notowania); po nim zostaje NaN = koniec notowań
                good = np.where(~mask, np.arange(len(col)), 0)
                np.maximum.accumulate(good, out=good)
                col[mask] = col[good[mask]]
                col[: np.argmax(~mask)] = np.nan
        irx, gspc = etf_load("^IRX"), etf_load("^GSPC")
        self.rf = np.array([(irx.get(d, (np.nan,))[0]) for d in self.dates], dtype=float)
        self.rf = np.nan_to_num(_ffill(self.rf)) / 100 / 252
        px = _ffill(np.array([gspc.get(d, (np.nan,))[0] for d in self.dates], dtype=float))
        sma = np.full(n, np.nan)
        c = np.cumsum(np.nan_to_num(px))
        sma[199:] = (c[199:] - np.r_[0, c[:-200]]) / 200
        self.trend_up = px > sma
        self.month_end = [i for i in range(n - 1) if self.dates[i][:7] != self.dates[i + 1][:7]]


def _ffill(a: np.ndarray) -> np.ndarray:
    out, last = a.copy(), np.nan
    for i, v in enumerate(out):
        if v == v:
            last = v
        else:
            out[i] = last
    return out


def backtest(pn: Panel, pick, start: str, trend: bool = False) -> np.ndarray:
    """pick(i) -> lista kolumn na koniec miesiąca i. Transakcja na zamknięciu i+1, trzymanie do następnej transakcji."""
    n = len(pn.dates)
    eq = np.ones(n)
    rebal = [i for i in pn.month_end if pn.dates[i] >= start and i >= 260]
    if not rebal:
        return eq
    first = rebal[0] + 1
    held: dict[int, float] = {}
    cash = 1.0
    nxt = {i + 1: i for i in rebal}
    for d in range(first, n):
        if d > first:
            for j in list(held):
                p0, p1 = pn.P[d - 1, j], pn.P[d, j]
                if p1 == p1 and p0 == p0:
                    held[j] *= p1 / p0
                else:   # koniec notowań: sprzedaż po ostatniej cenie, do gotówki
                    cash += held.pop(j)
            cash *= 1 + pn.rf[d]
        value = cash + sum(held.values())
        if d in nxt:
            i = nxt[d]
            cols = [] if (trend and not pn.trend_up[i]) else [j for j in pick(i) if pn.P[d, j] == pn.P[d, j]]
            new = {j: value / len(cols) for j in cols} if cols else {}
            turnover = sum(abs(new.get(j, 0.0) - held.get(j, 0.0)) for j in set(new) | set(held))
            value -= turnover * COST
            held = {j: value / len(cols) for j in cols} if cols else {}
            cash = value - sum(held.values())
        eq[d] = cash + sum(held.values())
    eq[:first] = 1.0
    return eq


def momentum_pick(pn: Panel, universe, n_top: int):
    def pick(i: int) -> list[int]:
        if i < 252:
            return []
        cols = [pn.col[t] for t in universe(i) if t in pn.col]
        p0, p1, p2 = pn.P[i - 252, cols], pn.P[i - 21, cols], pn.P[i, cols]
        ok = ~(np.isnan(p0) | np.isnan(p1) | np.isnan(p2))
        mom = np.where(ok, p1 / p0 - 1, -np.inf)
        order = np.argsort(-mom)
        return [cols[k] for k in order[:n_top] if ok[k]]
    return pick


def eligible(pn: Panel, universe, i: int) -> list[int]:
    cols = [pn.col[t] for t in universe(i) if t in pn.col]
    return [j for j in cols if pn.P[i, j] == pn.P[i, j] and pn.P[i - 252, j] == pn.P[i - 252, j]]


def stats(pn: Panel, eq: np.ndarray, start: str, end: str | None) -> dict:
    i0 = int(np.searchsorted(pn.dates, start))
    i1 = int(np.searchsorted(pn.dates, end)) if end else len(pn.dates)
    i0 = max(i0, int(np.argmax(eq != 1.0)) - 1)
    e = eq[i0:i1]
    yrs = (datetime.strptime(pn.dates[i1 - 1], "%Y-%m-%d") - datetime.strptime(pn.dates[i0], "%Y-%m-%d")).days / 365.25
    yearly: dict[str, list[float]] = {}
    for i in range(max(i0, 1), i1):
        yearly.setdefault(pn.dates[i][:4], [eq[i - 1], 0.0])[1] = eq[i]
    yr = {y: b / a - 1 for y, (a, b) in yearly.items() if y != "2026"}
    return {"cagr": (e[-1] / e[0]) ** (1 / yrs) - 1, "dd": float(np.max(1 - e / np.maximum.accumulate(e))),
            "worst": min(yr.values()) if yr else 0.0, "y20": sum(v >= 0.2 for v in yr.values()), "n": len(yr)}


def run_all() -> str:
    t0 = time.time()
    dates, snaps = membership()
    universe_all = sorted({t for d, s in zip(dates, snaps) if d >= "1998" for t in s} | set(snaps[0]))
    got, missing = download(universe_all + SECTORS + ["SPY"])
    pn = Panel(universe_all + SECTORS + ["SPY"])
    uni = lambda i: members_at(dates, snaps, pn.dates[i])  # noqa: E731
    lines = ["# Runda 4: pojedyncze spółki (momentum) i sektory", "",
             "Protokół: docs/09_PROTOKOL_TESTOW.md (runda 4). USD, z dywidendami, po kosztach, bez podatków i dźwigni.", "",
             "## Jakość danych (błąd przetrwania)", "",
             f"Spółki, które były w S&P 500 od 1998 r.: {len(universe_all)}, z notowaniami w Yahoo: {got - len(SECTORS) - 1}, "
             f"bez notowań (głównie upadłe/przejęte): {len(missing)}.", "",
             "| Rok | Spółek w odtworzonym składzie | Z notowaniami (do rankingu) |", "|---|---|---|"]
    for y in range(2000, 2027, 2):
        i = int(np.searchsorted(pn.dates, f"{y}-06-30"))
        lines.append(f"| {y} | {len(uni(i))} | {len(eligible(pn, uni, i))} |")
    lines.append("")

    strategies = {
        "S&P 500 (SPY) kupno i trzymanie": (lambda i: [pn.col.get("SPY")] if "SPY" in pn.col else [], False),
        f"Momentum {TOP_N} spółek": (momentum_pick(pn, uni, TOP_N), False),
        f"Momentum {TOP_N} spółek + filtr trendu": (momentum_pick(pn, uni, TOP_N), True),
        "Wszystkie spółki po równo (kontrola)": (lambda i: eligible(pn, uni, i), False),
        f"Rotacja sektorów (top {TOP_SECTORS} z 9)": (momentum_pick(pn, lambda i: SECTORS, TOP_SECTORS), False),
        f"Rotacja sektorów (top {TOP_SECTORS}) + filtr trendu": (momentum_pick(pn, lambda i: SECTORS, TOP_SECTORS), True),
        "Sektory po równo (kontrola)": (lambda i: [pn.col[s] for s in SECTORS if s in pn.col], False),
    }
    curves = {}
    for name, (pick, trend) in strategies.items():
        curves[name] = backtest(pn, pick, "2000-01-01", trend)
        log.info("%s gotowe (%.0fs)", name, time.time() - t0)
    rnd = []
    for s in range(RANDOM_RUNS):
        rng = random.Random(s)
        rnd.append(backtest(pn, lambda i, r=rng: r.sample(el, min(TOP_N, len(el))) if (el := eligible(pn, uni, i)) else [],
                            "2000-01-01"))
    log.info("losowe gotowe (%.0fs)", time.time() - t0)

    for title, a, b in PERIODS:
        lines += [f"## {title}", "", "| Strategia | Średnio rocznie | Maks. obsunięcie | Najgorszy rok | Lat ≥ 20% |",
                  "|---|---|---|---|---|"]
        for name, eq in curves.items():
            s = stats(pn, eq, a, b)
            lines.append(f"| {name} | **{s['cagr'] * 100:+.1f}%** | {s['dd'] * 100:.0f}% | {s['worst'] * 100:+.0f}% | "
                         f"{s['y20']}/{s['n']} |")
        rs = [stats(pn, eq, a, b) for eq in rnd]
        cg = sorted(x["cagr"] for x in rs)
        lines.append(f"| {TOP_N} losowych spółek (kontrola, {RANDOM_RUNS} losowań) | **{np.mean(cg) * 100:+.1f}%** "
                     f"(10–90%: {cg[len(cg) // 10] * 100:+.1f}…{cg[len(cg) * 9 // 10] * 100:+.1f}%) | "
                     f"{np.mean([x['dd'] for x in rs]) * 100:.0f}% | {np.mean([x['worst'] for x in rs]) * 100:+.0f}% | |")
        mom = stats(pn, curves[f"Momentum {TOP_N} spółek"], a, b)["cagr"]
        beat = np.mean([mom > c for c in cg])
        lines += ["", f"Momentum vs losowe: {(mom - np.mean(cg)) * 100:+.1f} pp rocznie; momentum lepsze niż "
                  f"{beat * 100:.0f}% losowań.", ""]
    lines.append(f"Czas: {(time.time() - t0) / 60:.1f} min")
    path = DATA_DIR / "reports" / f"stocks_{time.strftime('%Y%m%d_%H%M%S')}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)
