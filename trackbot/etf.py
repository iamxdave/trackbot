"""Strategie na ETF indeksowe (runda 3 protokołu): kupno i trzymanie, trend 200 dni (także z dźwignią 2x/3x), Dual Momentum.

Reguły wzięte z literatury BEZ dostrajania (docs/09_PROTOKOL_TESTOW.md, runda 3). Dane dzienne z Yahoo Finance.
python -m trackbot etf            – pobierz dane, policz, zapisz raport do data/reports/etf_*.md
"""
from __future__ import annotations

import csv
import logging
import time
from datetime import datetime, timezone

import numpy as np
import requests

from trackbot.config import DATA_DIR

log = logging.getLogger("etf")

TICKERS = {
    "^SP500TR": "S&P 500 z dywidendami", "^GSPC": "S&P 500 (cena, do sygnału)", "QQQ": "Nasdaq-100 (ETF, z dyw.)",
    "^NDX": "Nasdaq-100 (cena, do sygnału)", "^IRX": "bony skarbowe USA 13 tyg. (%)", "VGTSX": "akcje poza USA",
    "VFITX": "obligacje skarbowe USA 5–10 lat", "TQQQ": "3x Nasdaq-100", "QLD": "2x Nasdaq-100",
    "UPRO": "3x S&P 500", "SSO": "2x S&P 500",
}
FEE = 0.0095          # roczna opłata ETF z dźwignią
FIN_SPREAD = 0.005    # roczny koszt finansowania ponad stopę bonów, za każdą jednostkę pożyczki
SWITCH_COST = 0.001   # koszt zmiany pozycji
PUBLISHED = "2016-01-01"


def _path(t: str):
    return DATA_DIR / "history" / "etf" / f"{t.replace('^', '_')}.csv"


def download(tickers=TICKERS) -> None:
    (DATA_DIR / "history" / "etf").mkdir(parents=True, exist_ok=True)
    for t in tickers:
        r = requests.get(f"https://query1.finance.yahoo.com/v8/finance/chart/{t}",
                         params={"period1": 0, "period2": int(time.time()), "interval": "1d", "events": "div,split"},
                         headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
        r.raise_for_status()
        res = r.json()["chart"]["result"][0]
        off = int(res["meta"].get("gmtoffset", 0))
        close = res["indicators"]["quote"][0]["close"]
        adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose") or close
        with open(_path(t), "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["date", "close", "adjclose"])
            for ts, c, a in zip(res["timestamp"], close, adj):
                if c is not None and a is not None:
                    w.writerow([datetime.fromtimestamp(ts + off, tz=timezone.utc).strftime("%Y-%m-%d"), c, a])
        log.info("%s: zapisano %d dni", t, len(res["timestamp"]))


def load(t: str) -> dict[str, tuple[float, float]]:
    with open(_path(t), encoding="utf-8") as fh:
        return {r["date"]: (float(r["close"]), float(r["adjclose"])) for r in csv.DictReader(fh)}


class Market:
    """Wspólny kalendarz (dni sesji S&P 500) i dzienne zwroty wszystkich składników."""

    def __init__(self):
        raw = {t: load(t) for t in TICKERS}
        self.dates = sorted(raw["^SP500TR"])
        n = len(self.dates)

        def col(t: str, adj: bool = True) -> np.ndarray:
            out, last = np.full(n, np.nan), np.nan
            for i, d in enumerate(self.dates):
                if d in raw[t]:
                    last = raw[t][d][1 if adj else 0]
                out[i] = last
            return out

        self.price = {"SP": col("^GSPC", False), "NQ": col("^NDX", False)}
        irx = col("^IRX", False)
        self.rf = np.nan_to_num(irx) / 100 / 252
        self.r = {"CASH": self.rf.copy()}
        for key, t in (("SP", "^SP500TR"), ("NQ", "QQQ"), ("INTL", "VGTSX"), ("BOND", "VFITX"),
                       ("TQQQ", "TQQQ"), ("QLD", "QLD"), ("UPRO", "UPRO"), ("SSO", "SSO")):
            px = col(t)
            r = np.full(n, np.nan)
            r[1:] = px[1:] / px[:-1] - 1
            self.r[key] = r
        for base in ("SP", "NQ"):
            for lev in (2, 3):
                self.r[f"{base}{lev}"] = (lev * self.r[base] - (lev - 1) * self.rf
                                          - (FEE + FIN_SPREAD * (lev - 1)) / 252)

    def idx(self, d: str) -> int:
        return int(np.searchsorted(self.dates, d))


def sma_signal(m: Market, base: str, n: int = 200) -> np.ndarray:
    px = m.price[base]
    sma = np.full(len(px), np.nan)
    c = np.cumsum(np.nan_to_num(px))
    sma[n - 1:] = (c[n - 1:] - np.r_[0, c[:-n]]) / n
    with np.errstate(invalid="ignore"):
        return np.where(np.isnan(sma) | np.isnan(px), np.nan, (px > sma).astype(float))


def run(m: Market, decide, start: str, label: str) -> dict:
    """decide(i) -> klucz aktywa wybrany na zamknięciu dnia i; obowiązuje od zwrotu dnia i+2 (transakcja w dniu i+1)."""
    i0 = m.idx(start)
    n = len(m.dates)
    eq = np.ones(n)
    held, switches = None, 0
    pending: list[str | None] = [None, None]
    days_in = 0
    for i in range(i0, n):
        cur = pending[0]
        if cur is not None:
            if held is not None and cur != held:
                eq[i - 1] *= 1 - SWITCH_COST
                switches += 1
            held = cur
        r = m.r[held][i] if held is not None else 0.0
        eq[i] = eq[i - 1] * (1 + (0.0 if np.isnan(r) else r))
        days_in += held not in (None, "CASH", "BOND")
        pending = [pending[1], decide(i)]
    eq[:i0] = 1.0
    return {"label": label, "eq": eq, "i0": i0, "switches": switches, "in_market": days_in / max(1, n - i0)}


def stats(m: Market, res: dict, start: str, end: str | None = None) -> dict:
    i0 = max(m.idx(start), res["i0"])
    i1 = m.idx(end) if end else len(m.dates)
    eq = res["eq"][i0 - 1:i1] if i0 > 0 else res["eq"][:i1]
    years = (datetime.strptime(m.dates[i1 - 1], "%Y-%m-%d") - datetime.strptime(m.dates[i0], "%Y-%m-%d")).days / 365.25
    cagr = (eq[-1] / eq[0]) ** (1 / years) - 1
    dd = float(np.max(1 - eq / np.maximum.accumulate(eq)))
    yearly = {}
    for i in range(i0, i1):
        y = m.dates[i][:4]
        yearly.setdefault(y, [res["eq"][i - 1], 0.0])[1] = res["eq"][i]
    yr = {y: b / a - 1 for y, (a, b) in yearly.items()}
    full = [v for y, v in yr.items() if m.dates[i1 - 1][:4] != y or m.dates[i1 - 1][5:] >= "12-20"]
    return {"cagr": cagr, "dd": dd, "worst": min(full), "best": max(full), "pos": sum(v > 0 for v in full) / len(full),
            "y20": sum(v >= 0.2 for v in full), "n_years": len(full), "yearly": yr, "years": years}


def strategies(m: Market) -> list[dict]:
    out = []
    sig = {b: sma_signal(m, b) for b in ("SP", "NQ")}
    for base, start, name in (("SP", "1989-01-03", "S&P 500"), ("NQ", "1999-03-12", "Nasdaq-100")):
        out.append(run(m, lambda i, b=base: b, start, f"{name}: kupno i trzymanie"))
        for lev in (1, 2, 3):
            key = base if lev == 1 else f"{base}{lev}"
            out.append(run(m, lambda i, k=key, s=sig[base]: None if np.isnan(s[i]) else (k if s[i] > 0 else "CASH"),
                           start, f"{name}: trend 200 dni {lev}x"))
        out.append(run(m, lambda i, k=f"{base}3": k, start, f"{name}: 3x zawsze (bez filtra)"))

    sp_tr = np.cumprod(1 + np.nan_to_num(m.r["SP"]))
    intl = np.cumprod(1 + np.nan_to_num(m.r["INTL"]))
    tb = np.cumprod(1 + m.rf)
    month_end = [i < len(m.dates) - 1 and m.dates[i][:7] != m.dates[i + 1][:7] for i in range(len(m.dates))]
    state = {"k": None}

    def gem(i):
        if i < 252 or not month_end[i]:
            return state["k"]
        us, w, cash = sp_tr[i] / sp_tr[i - 252] - 1, intl[i] / intl[i - 252] - 1, tb[i] / tb[i - 252] - 1
        state["k"] = ("SP" if us >= w else "INTL") if us > cash else "BOND"
        return state["k"]

    out.append(run(m, gem, "1997-06-02", "Dual Momentum (GEM)"))
    return out


def validate(m: Market) -> list[str]:
    lines = ["## Sprawdzenie symulacji ETF z dźwignią na prawdziwych funduszach", "",
             "| Fundusz | Okres | Prawdziwy (średnio rocznie) | Symulacja | Różnica |", "|---|---|---|---|---|"]
    for real, sim in (("TQQQ", "NQ3"), ("QLD", "NQ2"), ("UPRO", "SP3"), ("SSO", "SP2")):
        r = m.r[real]
        i0 = int(np.argmax(~np.isnan(r))) + 1
        yrs = (len(m.dates) - i0) / 252
        a = np.prod(1 + r[i0:]) ** (1 / yrs) - 1
        b = np.prod(1 + m.r[sim][i0:]) ** (1 / yrs) - 1
        lines.append(f"| {real} | {m.dates[i0]} – {m.dates[-1]} | {a * 100:+.1f}% | {b * 100:+.1f}% | {(b - a) * 100:+.1f} pp |")
    return lines + [""]


def signal_now(m: Market) -> str:
    lines = ["Sygnał trendu 200 dni (decyzja na zamknięciu, transakcja na następnej sesji):"]
    for base, name in (("SP", "S&P 500"), ("NQ", "Nasdaq-100")):
        px = m.price[base]
        i = len(px) - 1
        sma = float(np.mean(px[i - 199:i + 1]))
        on = px[i] > sma
        lines.append(f"  {name}: {px[i]:.2f} vs średnia 200 dni {sma:.2f} ({(px[i] / sma - 1) * 100:+.1f}%) → "
                     f"{'TRZYMAJ indeks (z dźwignią)' if on else 'GOTÓWKA / bony'} [{m.dates[i]}]")
    return "\n".join(lines)


def report(m: Market) -> str:
    res = strategies(m)
    lines = ["# Runda 3: ETF na indeksy (reguły z literatury, bez dostrajania)", "",
             "Protokół: docs/09_PROTOKOL_TESTOW.md (runda 3). Zwroty w USD, z dywidendami, po kosztach, bez podatków.", ""]
    lines += validate(m)
    for title, start, end in (("Po publikacji reguł: 2016-01 → dziś (prawdziwy test poza próbą)", PUBLISHED, None),
                              ("Przed publikacją: od początku danych do 2015-12", "1900-01-01", PUBLISHED),
                              ("Cała historia", "1900-01-01", None)):
        lines += [f"## {title}", "", "| Strategia | Średnio rocznie | Maks. obsunięcie | Najgorszy rok | Lat na plus | "
                  "Lat ≥ 20% | W rynku | Zmian / rok |", "|---|---|---|---|---|---|---|---|"]
        for r in res:
            s = stats(m, r, start, end)
            lines.append(f"| {r['label']} | **{s['cagr'] * 100:+.1f}%** | {s['dd'] * 100:.0f}% | {s['worst'] * 100:+.0f}% | "
                         f"{s['pos'] * 100:.0f}% | {s['y20']}/{s['n_years']} | {r['in_market'] * 100:.0f}% | "
                         f"{r['switches'] / ((len(m.dates) - r['i0']) / 252):.1f} |")
        lines.append("")
    lines += ["## Rok po roku od 2016 (wybrane)", ""]
    pick = [r for r in res if any(k in r["label"] for k in ("kupno", "trend 200 dni 2x", "trend 200 dni 3x", "GEM"))]
    yrs = sorted({y for r in pick for y in stats(m, r, PUBLISHED)["yearly"]})
    lines += ["| Strategia | " + " | ".join(yrs) + " |", "|---|" + "---|" * len(yrs)]
    for r in pick:
        yr = stats(m, r, PUBLISHED)["yearly"]
        lines.append(f"| {r['label']} | " + " | ".join(f"{yr[y] * 100:+.0f}%" if y in yr else "" for y in yrs) + " |")
    path = DATA_DIR / "reports" / f"etf_{time.strftime('%Y%m%d_%H%M%S')}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return str(path)
