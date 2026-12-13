"""Sezonowość: czy o danej godzinie rynek ostatnio regularnie rośnie/spada (np. "od 4 dni o 4:00 rośnie")."""
from __future__ import annotations

import math
from collections import defaultdict

import numpy as np

HOUR_MS = 3_600_000
DAYS = ["Pon", "Wt", "Śr", "Czw", "Pt", "Sob", "Nd"]


def hourly_returns(open_time: np.ndarray, open_: np.ndarray, close: np.ndarray) -> dict[int, float]:
    hk = np.asarray(open_time, dtype=np.int64) // HOUR_MS
    if len(hk) == 0:
        return {}
    keys, first = np.unique(hk, return_index=True)
    last = np.append(first[1:] - 1, len(hk) - 1)
    rets = close[last] / open_[first] - 1.0
    return dict(zip(keys.tolist(), rets.tolist()))


def hourly_volumes(open_time: np.ndarray, volume: np.ndarray) -> dict[int, float]:
    hk = np.asarray(open_time, dtype=np.int64) // HOUR_MS
    out: dict[int, float] = defaultdict(float)
    for k, v in zip(hk.tolist(), volume.tolist()):
        out[k] += v
    return dict(out)


def bias_for_hour(hour_key: int, hourly: dict[int, float], days: int = 7, min_days: int = 4) -> float:
    """(dni ze wzrostem - dni ze spadkiem) / liczba dni dla tej samej godziny w poprzednich dniach. Zakres -1..1."""
    vals = [hourly[k] for k in (hour_key - 24 * d for d in range(1, days + 1)) if k in hourly]
    if len(vals) < min_days:
        return 0.0
    pos = sum(1 for v in vals if v > 0)
    neg = sum(1 for v in vals if v < 0)
    return (pos - neg) / len(vals)


def seasonal_bias(open_time: np.ndarray, open_: np.ndarray, close: np.ndarray,
                  hourly: dict[int, float] | None = None, days: int = 7, min_days: int = 4) -> np.ndarray:
    if hourly is None:
        hourly = hourly_returns(open_time, open_, close)
    hk = np.asarray(open_time, dtype=np.int64) // HOUR_MS
    if len(hk) == 0:
        return np.array([])
    keys, inv = np.unique(hk, return_inverse=True)
    vals = np.array([bias_for_hour(int(k), hourly, days, min_days) for k in keys.tolist()])
    return vals[inv]


def _stats(values: list[float]) -> tuple[float, float, float, float]:
    n = len(values)
    mean = sum(values) / n
    std = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1)) if n > 1 else 0.0
    t = mean / (std / math.sqrt(n)) if std > 0 else 0.0
    win = sum(1 for v in values if v > 0) / n
    return mean, t, win, sum(abs(v) for v in values) / n


def streaks(hourly: dict[int, float], min_streak: int = 4, max_days: int = 14) -> list[dict]:
    """Godziny, w których ruch ma ten sam kierunek przez min_streak kolejnych dni."""
    if not hourly:
        return []
    last_key = max(hourly)
    last_day = last_key // 24
    out = []
    for hod in range(24):
        seq = []
        day = last_day if last_day * 24 + hod <= last_key else last_day - 1
        for d in range(max_days):
            r = hourly.get((day - d) * 24 + hod)
            if r is None:
                break
            seq.append(r)
        if not seq or seq[0] == 0:
            continue
        sign = 1 if seq[0] > 0 else -1
        n = 0
        for r in seq:
            if r * sign > 0:
                n += 1
            else:
                break
        if n >= min_streak:
            out.append({"hour": hod, "days": n, "direction": "wzrost" if sign > 0 else "spadek",
                        "avg_pct": sum(seq[:n]) / n * 100})
    return sorted(out, key=lambda s: -s["days"])


def report_from_hourly(symbol: str, hourly: dict[int, float], volumes: dict[int, float] | None = None) -> str:
    if len(hourly) < 48:
        return f"# Sezonowość {symbol}\n\nZa mało danych (potrzeba min. 2 dni).\n"
    by_hod: dict[int, list[float]] = defaultdict(list)
    by_dow: dict[int, list[float]] = defaultdict(list)
    vol_hod: dict[int, list[float]] = defaultdict(list)
    for k in sorted(hourly):
        r = hourly[k]
        by_hod[k % 24].append(r)
        by_dow[((k // 24) + 3) % 7].append(r)
        if volumes and k in volumes:
            vol_hod[k % 24].append(volumes[k])
    avg_vol = (sum(sum(v) for v in vol_hod.values()) / max(1, sum(len(v) for v in vol_hod.values()))) if vol_hod else 0

    days = len(hourly) // 24
    lines = [f"# Sezonowość {symbol}", "",
             f"Dane: ~{days} dni, godziny w **UTC** (Polska = UTC+1 zimą, UTC+2 latem).", "",
             "## Godzina dnia", "",
             "| Godz. UTC | Śr. zwrot % | t-stat | % wzrostów | Śr. |ruch| % | Wolumen vs średnia |",
             "|---|---|---|---|---|---|"]
    for hod in range(24):
        vals = by_hod.get(hod)
        if not vals:
            continue
        mean, t, win, absm = _stats(vals)
        vrel = (sum(vol_hod[hod]) / len(vol_hod[hod]) / avg_vol) if vol_hod.get(hod) and avg_vol else float("nan")
        flag = " **" if abs(t) >= 2 else ""
        lines.append(f"| {hod:02d}:00{flag} | {mean * 100:+.3f} | {t:+.2f} | {win * 100:.0f}% | {absm * 100:.3f} | {vrel:.2f}x |")
    lines += ["", "## Dzień tygodnia", "", "| Dzień | Śr. zwrot godz. % | t-stat | % wzrostów |", "|---|---|---|---|"]
    for dow in range(7):
        vals = by_dow.get(dow)
        if not vals:
            continue
        mean, t, win, _ = _stats(vals)
        lines.append(f"| {DAYS[dow]} | {mean * 100:+.4f} | {t:+.2f} | {win * 100:.0f}% |")
    lines += ["", "## Aktualne serie (ta sama godzina, ten sam kierunek dzień po dniu)", ""]
    st = streaks(hourly)
    if st:
        for s in st:
            lines.append(f"- {s['hour']:02d}:00 UTC: {s['days']} dni z rzędu {s['direction']} (śr. {s['avg_pct']:+.2f}%)")
    else:
        lines.append("- brak serii >= 4 dni")
    lines += ["", "> Uwaga: przy 24 godzinach ~1 wynik z |t| >= 2 może wyjść przypadkiem. "
              "Traktuj to jako wskazówkę, nie pewnik. Bot używa tego tylko jako małej składowej wyniku.", ""]
    return "\n".join(lines)
