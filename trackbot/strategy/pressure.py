"""Strategia bazowa: kupuj przy wsparciu / na zapłonie, gdy agresywni kupujący przejmują rynek,
wychodź wcześnie, gdy zaczyna dominować agresywna sprzedaż."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from trackbot.strategy.params import StrategyParams


def _clip(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


@dataclass(slots=True)
class EntrySignal:
    setup: str
    stop: float
    score: float


class PressureStrategy:
    name = "pressure_v1"

    def __init__(self, params: StrategyParams):
        self.p = params

    def components(self, f: dict, news: float | None = None, book: float | None = None) -> dict[str, float]:
        """Składowe wyniku. Newsy i order book NIE wchodzą do wyniku: w historii nie ma tych danych, więc ich wag
        nie da się nauczyć. Newsy działają tylko jako bezpiecznik (news_veto / wyjście „zle_newsy”)."""
        p = self.p
        ds = f["dist_support"]
        if ds != ds:
            support = -0.5  # brak wsparcia pod ceną = "łapanie spadającego noża"
        else:
            support = 1.0 - _clip(ds / p.support_zone_atr, 0.0, 2.0)
            if support > 0:
                support *= min(1.0, 0.5 + 0.25 * f["support_strength"])
        comps = {
            "flow": (f["buy_ratio_5"] - 0.5) * 2.0,
            "cvd": f["cvd_15"],
            "volume": _clip(f["vol_z"] / 3.0, 0.0, 1.0) * (1.0 if f["ret_5"] >= 0 else -1.0),
            "trend": _clip(f["htf_trend"] / 3.0),
            "support": support,
            "season": f["seasonal"],
        }
        return comps

    def score(self, comps: dict[str, float]) -> float:
        p = self.p
        weights = {"flow": p.w_flow, "cvd": p.w_cvd, "volume": p.w_volume, "trend": p.w_trend,
                   "support": p.w_support, "season": p.w_season}
        den = sum(weights[k] for k in comps)
        if den <= 0:
            return 0.0
        return sum(weights[k] * v for k, v in comps.items()) / den

    def entry_signal(self, f: dict, news: float | None = None, book: float | None = None) -> EntrySignal | None:
        if not f["ready"]:
            return None
        p = self.p
        comps = self.components(f, news, book)
        s = self.score(comps)
        if s < p.entry_threshold or f["rsi"] > p.rsi_max or f["htf_trend"] < p.min_trend:
            return None
        if news is not None and news <= -p.news_veto:
            return None
        if comps["flow"] <= 0:
            return None
        c, a, ds = f["close"], f["atr"], f["dist_support"]
        if not math.isnan(ds) and 0.0 <= ds <= p.support_zone_atr:
            setup, stop = "support_bounce", f["support"] - p.stop_buffer_atr * a
        elif f["breakout"] > 0 and f["vol_z"] >= p.breakout_vol_z:
            setup, stop = "ignition", c - p.stop_atr * a
        else:
            return None
        return EntrySignal(setup, min(stop, c - 0.25 * a), s)

    def entry_candidates(self, c: dict[str, np.ndarray]) -> np.ndarray:
        """Wektorowo (backtest): świece, na których entry_signal bez newsów i order booka MOŻE dać sygnał.

        To nadzbiór – ostateczną decyzję zawsze podejmuje entry_signal. Musi odpowiadać logice entry_signal.
        """
        p = self.p
        ds = c["dist_support"]
        with np.errstate(invalid="ignore", divide="ignore"):
            support = 1.0 - np.clip(ds / p.support_zone_atr, 0.0, 2.0)
            support = np.where(support > 0, support * np.minimum(1.0, 0.5 + 0.25 * c["support_strength"]), support)
            support = np.where(np.isnan(ds), -0.5, support)
            flow = (c["buy_ratio_5"] - 0.5) * 2.0
            volume = np.clip(c["vol_z"] / 3.0, 0.0, 1.0) * np.where(c["ret_5"] >= 0, 1.0, -1.0)
            trend = np.clip(c["htf_trend"] / 3.0, -1.0, 1.0)
            den = p.w_flow + p.w_cvd + p.w_volume + p.w_trend + p.w_support + p.w_season
            if den > 0:
                score = (p.w_flow * flow + p.w_cvd * c["cvd_15"] + p.w_volume * volume + p.w_trend * trend
                         + p.w_support * support + p.w_season * c["seasonal"]) / den
            else:
                score = np.zeros(len(ds))
            setup = (((ds >= 0.0) & (ds <= p.support_zone_atr))
                     | ((c["breakout"] > 0) & (c["vol_z"] >= p.breakout_vol_z)))
            return ((c["ready"] > 0) & (score >= p.entry_threshold - 1e-9) & ~(c["rsi"] > p.rsi_max)
                    & ~(c["htf_trend"] < p.min_trend) & (flow > 0) & setup)

    def exit_reason(self, f: dict, bars_held: int, news: float | None = None, book: float | None = None) -> str | None:
        p = self.p
        if bars_held >= p.max_hold_bars:
            return "limit_czasu"
        if news is not None and news <= -p.news_veto:
            return "zle_newsy"
        if not f["ready"]:
            return None
        if f["buy_ratio_5"] < p.exit_buy_ratio and f["cvd_15"] < -p.exit_cvd and f["vol_z"] > p.exit_vol_z:
            return "presja_sprzedazy"
        if self.score(self.components(f, news, book)) <= -p.exit_score:
            return "odwrocenie_sygnalu"
        return None
