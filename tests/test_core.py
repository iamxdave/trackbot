import random

import numpy as np

from trackbot.agent import Agent
from trackbot.backtest import prepared_from_matrix, run_backtest
from trackbot.core.models import Side
from trackbot.features import compute_features, feature_matrix
from trackbot.indicators.orderflow import BurstDetector, book_imbalance
from trackbot.indicators.seasonality import bias_for_hour, streaks
from trackbot.indicators.ta import atr, rolling_sum, rsi
from trackbot.news.sentiment import score_text
from trackbot.risk.manager import RiskManager
from trackbot.strategy.params import PARAM_SPACE, StrategyParams

RISK = {"max_risk_per_trade": 0.01, "max_daily_loss": 0.03, "max_position_pct": 0.25, "max_open_positions": 2,
        "max_consecutive_losses": 2, "cooldown_minutes": 60, "min_stop_pct": 0.003, "max_spread_bps": 3}
COSTS = {"fee_rate": 0.001, "slippage_bps": 2, "default_spread_bps": 1.0, "min_notional": 10}


def synthetic(n=3000, seed=1):
    rng = np.random.default_rng(seed)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.001, n)))
    open_ = np.concatenate(([close[0]], close[:-1]))
    high = np.maximum(open_, close) * (1 + rng.uniform(0, 0.001, n))
    low = np.minimum(open_, close) * (1 - rng.uniform(0, 0.001, n))
    vol = rng.uniform(5, 15, n)
    tb = vol * rng.uniform(0.3, 0.7, n)
    t = (np.arange(n, dtype=np.int64) * 60_000) + 1_700_000_000_000
    return {"open_time": t, "open": open_, "high": high, "low": low, "close": close, "volume": vol, "taker_buy": tb}


def test_indicators_basic():
    assert np.allclose(rolling_sum(np.arange(5.0), 2)[1:], [1, 3, 5, 7])
    up = np.linspace(1, 2, 100)
    assert rsi(up)[-1] > 99
    a = synthetic(200)
    assert np.all(atr(a["high"], a["low"], a["close"]) > 0)


def test_features_no_lookahead():
    a = synthetic(1200)
    full = compute_features(a)
    cut = {k: v[:900] for k, v in a.items()}
    part = compute_features(cut)
    for k in ("support", "vol_z", "buy_ratio_5", "rsi", "seasonal"):
        x, y = full[k][899], part[k][899]
        assert (np.isnan(x) and np.isnan(y)) or abs(x - y) < 1e-9, k


def test_risk_sizing_and_daily_limit():
    r = RiskManager(RISK)
    qty = r.position_size(10_000, 10_000, 100.0, 98.0, 0.05, 0.001)
    assert abs(qty - 25.0) < 1e-6  # 1% ryzyka dałoby 50 szt., ale limit 25% kapitału tnie do 25
    qty2 = r.position_size(10_000, 10_000, 100.0, 80.0, 0.05, 0.001)
    assert abs(qty2 - 5.0) < 1e-6  # stop 20 USD dalej -> 100 USD ryzyka / 20 = 5 szt.
    r.new_tick(0, 10_000)
    assert r.new_tick(1000, 9_600) is True
    ok, why = r.can_open(2000, 0)
    assert not ok and "dzienny" in why


def test_consecutive_losses_pause():
    r = RiskManager(RISK)
    r.on_trade_closed(0, -1)
    r.on_trade_closed(1, -1)
    assert not r.can_open(2, 0)[0]


def test_agent_fees_and_pnl():
    ag = Agent("t", StrategyParams(), RISK, 1000, COSTS)
    from trackbot.core.models import OrderIntent
    buy = OrderIntent("X", Side.BUY, 1.0, "test", stop=90, atr=1)
    ag.apply_fill(ag.paper_fill(buy, 100, 100, 0), buy)
    sell = ag.force_exit("X", "test")
    fill = ag.paper_fill(sell, 100, 100, 1)
    ag.apply_fill(fill, sell)
    assert fill.pnl < 0 and ag.equity() < 1000  # ta sama cena = strata o prowizje i poślizg
    assert ag.trades == 1


def test_backtest_runs():
    a = synthetic(3000)
    prepared = prepared_from_matrix("X", feature_matrix(compute_features(a)))
    ag = Agent("t", StrategyParams(entry_threshold=0.05), {**RISK, "max_risk_per_trade": 0.03}, 10_000, COSTS)
    m = run_backtest(ag, prepared, 300, prepared["n"], COSTS)
    assert m["equity"] > 0 and m["max_dd_pct"] >= 0


def test_fast_backtest_equals_full_scan():
    rng = random.Random(3)
    prepared = prepared_from_matrix("X", feature_matrix(compute_features(synthetic(6000, seed=5))))
    risk = {**RISK, "max_risk_per_trade": 0.03, "max_consecutive_losses": 3}
    params = [StrategyParams(entry_threshold=0.05)] + [StrategyParams.random(rng) for _ in range(15)]
    traded = 0
    for p in params:
        p.entry_threshold = min(p.entry_threshold, 0.15)
        fast = run_backtest(Agent("f", p, risk, 10_000, COSTS), prepared, 300, prepared["n"], COSTS, fast=True)
        full = run_backtest(Agent("s", p, risk, 10_000, COSTS), prepared, 300, prepared["n"], COSTS, fast=False)
        for k in ("equity", "trades", "max_dd_pct", "win_rate"):
            assert abs(fast[k] - full[k]) < 1e-9, (k, fast[k], full[k])
        traded += full["trades"] > 0
    assert traded >= 3


def test_params_mutation_in_bounds():
    rng = random.Random(0)
    p = StrategyParams()
    for _ in range(200):
        p = p.mutate(rng, 1.0, 0.5).crossover(StrategyParams.random(rng), rng)
        for k, (lo, hi) in PARAM_SPACE.items():
            assert lo <= getattr(p, k) <= hi


def test_seasonality():
    hourly = {k: 0.01 for k in range(24 * 10)}
    assert bias_for_hour(24 * 9 + 4, hourly) == 1.0
    assert streaks(hourly)[0]["days"] >= 4


def test_burst_and_book():
    d = BurstDetector(window_sec=5, baseline_sec=60, volume_mult=3, min_move_bps=5, cooldown_sec=1)
    ts, ev = 0, None
    for _ in range(600):
        ts += 100
        d.update(ts, 100.0, 1.0, True)
    for i in range(20):
        ts += 50
        ev = d.update(ts, 100.0 + i * 0.05, 20.0, True) or ev
    assert ev and ev["direction"] == "up"
    assert book_imbalance([(1, 3)], [(2, 1)]) == 0.5


def test_sentiment():
    assert score_text("Exchange hacked, $100M stolen")[0] < -0.5
    assert score_text("Bitcoin ETF approval sparks rally")[0] > 0.5
