import numpy as np

from trackbot.bars import BarCosts, SymbolBars, run_trend
from trackbot.sizing import Sizing
from trackbot.strategy.revert import RevertParams
from trackbot.trend_trader import BASE_KEYS, TrendTrader
from tests.test_bars import make_bars, params, walk


def replay(sb, p, i0, i1, costs, sizing=None):
    tr = TrendTrader("X", p, costs, 10_000.0, sizing=sizing)
    tr.add_history({k: sb.base[k][:i0] for k in BASE_KEYS})
    for i in range(i0, i1):
        tr.on_bar_open(int(sb.t[i]), sb.o[i])
        bar = {k: (int(sb.base[k][i]) if k == "open_time" else float(sb.base[k][i])) for k in BASE_KEYS}
        tr.on_bar_closed(bar, sb.fund[i])
    return tr


def check(sb, p, i0, i1, costs=BarCosts(), sizing=None):
    ref = run_trend(sb, p, i0, i1, costs, sizing=sizing)
    tr = replay(sb, p, i0, i1, costs, sizing)
    ref_trades = [t for t in ref["trade_list"] if t[5] != "koniec_okresu"]
    assert len(ref_trades) > 3
    assert len(tr.trades) == len(ref_trades)
    for a, b in zip(tr.trades, ref_trades):
        assert a[:3] == b[:3] and a[5] == b[5], (a, b)
        assert abs(a[3] - b[3]) < 1e-6
    if tr.pos is None:
        assert abs(tr.cash / 10_000 - 1 - ref["return"]) < 1e-9
    return ref


def test_live_trader_matches_backtest_1h_4h():
    t0 = 1_600_000_000_000 // 900_000 * 900_000
    fund_t = [t0 + k * 8 * 3_600_000 + 1 for k in range(200)]
    rng = np.random.default_rng(0)
    sb = make_bars(walk(6000, 11), seed=3, fund_t=fund_t, fund_r=rng.normal(0.0001, 0.0003, 200).tolist())
    check(sb, params(tf_idx=1.5, entry_n=20, exit_n=10, trend_n=50), 800, 6000)
    check(sb, params(tf_idx=2.5, entry_n=10, exit_n=8, trend_n=20, max_hold=20), 800, 6000)


def test_live_trader_matches_backtest_15m_long_only():
    sb = make_bars(walk(1500, 12))
    check(sb, params(tf_idx=0.5, short_on=0.0), 300, 1500)


def test_dynamic_sizing_and_leverage_match_live():
    sb = make_bars(walk(6000, 13), seed=4)
    p = params(tf_idx=1.5, entry_n=15, exit_n=8, trend_n=40)
    kelly = Sizing(mode="kelly", risk=0.02, risk_min=0.005, risk_max=0.08, kelly_frac=0.5, window=20, min_trades=5,
                   max_leverage=3.0)
    dd = Sizing(mode="dd", risk_min=0.005, risk_max=0.06, dd_max=0.2, max_leverage=5.0)
    r_k = check(sb, p, 800, 6000, sizing=kelly)
    r_d = check(sb, p, 800, 6000, sizing=dd)
    r_f = check(sb, p, 800, 6000)
    assert len({round(r_k["return"], 9), round(r_d["return"], 9), round(r_f["return"], 9)}) == 3


def test_revert_family_matches_live_and_has_no_lookahead():
    sb = make_bars(walk(6000, 14), seed=6)
    p = RevertParams(tf_idx=1.5, trend_n=60, mean_n=10, rsi_n=3, rsi_low=25, rsi_exit=60, dev_atr=0.3, stop_atr=3,
                     trail_atr=10, max_hold=20)
    ref = check(sb, p, 800, 6000)
    cut = SymbolBars("X", {k: v[:4000] for k, v in sb.base.items()}, np.array([], np.int64), np.array([]))
    a = run_trend(sb, p, 800, 4000, BarCosts())
    b = run_trend(cut, p, 800, 4000, BarCosts())
    assert a["trade_list"] == b["trade_list"] and ref["trades"] > 3
