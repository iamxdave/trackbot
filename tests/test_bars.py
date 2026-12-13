import numpy as np

from trackbot.bars import BarCosts, SymbolBars, run_trend
from trackbot.strategy.trend import TrendParams

STEP = 900_000


def make_bars(close, seed=0, fund_t=None, fund_r=None):
    rng = np.random.default_rng(seed)
    close = np.asarray(close, dtype=float)
    n = len(close)
    open_ = np.r_[close[0], close[:-1]]
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.002, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.002, n))
    vol = rng.uniform(50, 150, n)
    base = {"open_time": np.arange(n, dtype=np.int64) * STEP + 1_600_000_000_000 // STEP * STEP,
            "open": open_, "high": high, "low": low, "close": close, "volume": vol,
            "taker_buy": vol * rng.uniform(0.4, 0.6, n)}
    ft = np.array(fund_t if fund_t is not None else [], dtype=np.int64)
    fr = np.array(fund_r if fund_r is not None else [], dtype=float)
    return SymbolBars("X", base, ft, fr)


def walk(n, seed, drift=0.0):
    rng = np.random.default_rng(seed)
    return 100 * np.exp(np.cumsum(rng.normal(drift, 0.004, n)))


def params(**kw):
    base = dict(tf_idx=0.5, entry_n=20, exit_n=10, trend_n=50, er_min=0.0, flow_min=0.40, stop_atr=2.0,
                trail_atr=3.0, max_hold=200, long_on=1.0, short_on=1.0, risk_per_trade=0.01)
    base.update(kw)
    return TrendParams.from_dict(base)


def test_no_lookahead_truncation():
    """Wynik do chwili T nie może zależeć od danych po T."""
    close = walk(6000, 1)
    full = make_bars(close)
    cut = SymbolBars("X", {k: v[:4000] for k, v in full.base.items()}, np.array([], np.int64), np.array([]))
    for tf in (0.5, 1.5, 2.5):
        p = params(tf_idx=tf)
        a = run_trend(full, p, 500, 4000, BarCosts())
        b = run_trend(cut, p, 500, 4000, BarCosts())
        assert a["trade_list"] == b["trade_list"]
        assert abs(a["return"] - b["return"]) < 1e-12


def test_short_profits_in_downtrend_and_long_in_uptrend():
    down = make_bars(walk(4000, 2, drift=-0.0015))
    up = make_bars(walk(4000, 3, drift=0.0015))
    r_short = run_trend(down, params(long_on=0.0), 300, 4000, BarCosts())
    r_long = run_trend(up, params(short_on=0.0), 300, 4000, BarCosts())
    assert r_short["shorts"] > 0 and r_short["longs"] == 0 and r_short["return"] > 0
    assert r_long["longs"] > 0 and r_long["shorts"] == 0 and r_long["return"] > 0


def test_costs_reduce_result_and_disabled_sides_do_nothing():
    sb = make_bars(walk(5000, 4))
    p = params()
    free = run_trend(sb, p, 300, 5000, BarCosts(0.0, 0.0, 0.0))
    paid = run_trend(sb, p, 300, 5000, BarCosts())
    assert free["trades"] > 0 and paid["trades"] > 0 and paid["return"] < free["return"]
    none = run_trend(sb, params(long_on=0.0, short_on=0.0), 300, 5000, BarCosts())
    assert none["trades"] == 0 and none["return"] == 0


def test_funding_long_pays_short_receives():
    close = np.r_[np.full(400, 100.0), np.linspace(100, 130, 600)]
    t0 = 1_600_000_000_000 // STEP * STEP
    fund_t = [t0 + k * 8 * 3_600_000 + 1 for k in range(30)]
    flat = make_bars(close, seed=5)
    paid = make_bars(close, seed=5, fund_t=fund_t, fund_r=[0.001] * 30)
    p = params(long_on=1.0, short_on=0.0, er_min=0.0)
    a = run_trend(flat, p, 100, 1000, BarCosts(0, 0, 0))
    b = run_trend(paid, p, 100, 1000, BarCosts(0, 0, 0))
    assert a["trades"] > 0 and b["return"] < a["return"]
    falling = close[::-1].copy()
    p2 = params(long_on=0.0, short_on=1.0)
    c = run_trend(make_bars(falling, seed=5), p2, 100, 1000, BarCosts(0, 0, 0))
    d = run_trend(make_bars(falling, seed=5, fund_t=fund_t, fund_r=[0.001] * 30), p2, 100, 1000, BarCosts(0, 0, 0))
    assert c["trades"] > 0 and d["return"] > c["return"]
