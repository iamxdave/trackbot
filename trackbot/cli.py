from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from trackbot.config import DATA_DIR, load_config
from trackbot.logutil import setup_logging

log = logging.getLogger("trackbot")


def cmd_download(cfg: dict, args) -> None:
    from datetime import datetime, timezone

    from trackbot.data.history import download, download_funding

    start_ms = None
    if args.start:
        start_ms = int(datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)

    async def run():
        for sym in args.symbols or cfg["symbols"]:
            await download(cfg, sym, args.days, args.source, args.market, args.interval, start_ms)
            if args.market == "um":
                from trackbot.core.models import now_ms
                await download_funding(cfg, sym, start_ms if start_ms is not None else now_ms() - args.days * 86_400_000)

    asyncio.run(run())


def cmd_analyze(cfg: dict, args) -> None:
    from trackbot.data.history import load_history
    from trackbot.indicators.seasonality import hourly_returns, hourly_volumes, report_from_hourly

    for sym in args.symbols or cfg["symbols"]:
        a = load_history(sym)
        text = report_from_hourly(sym, hourly_returns(a["open_time"], a["open"], a["close"]),
                                  hourly_volumes(a["open_time"], a["volume"]))
        path = DATA_DIR / "reports" / f"seasonality_{sym}.md"
        path.write_text(text, encoding="utf-8")
        print(text)
        print(f"Zapisano: {path}\n")


def cmd_evolve(cfg: dict, args) -> None:
    from trackbot.evolution import evolve

    ev = cfg["evolution"]
    final = evolve(cfg, args.symbols or cfg["symbols"], args.generations or ev["generations"],
                   args.population or ev["population"], args.workers if args.workers is not None else ev["workers"])
    print("\nTOP 5 (wynik = 40% trening + 60% walidacja):")
    for i, g in enumerate(final[:5], 1):
        v = g["val"]
        print(f"{i}. ryzyko {g['params']['risk_per_trade'] * 100:.2f}% | walidacja: zwrot {v['return_pct']:+.2f}% "
              f"DD {v['max_dd_pct']:.2f}% transakcje {v['trades']} win {v['win_rate']:.0f}%")
    print(f"\nZapisano populację do {DATA_DIR / 'population.json'} – arena użyje jej przy następnym starcie "
          f"(usuń data/arena_state.json, żeby zacząć arenę od nowa).")


def cmd_backtest(cfg: dict, args) -> None:
    from trackbot.backtest import evaluate, prepare_symbol
    from trackbot.evolution import load_population
    from trackbot.strategy.params import StrategyParams

    params = StrategyParams()
    if args.agent != "default":
        genomes = load_population()
        if not genomes:
            sys.exit("Brak data/population.json – uruchom najpierw: python -m trackbot evolve")
        params = StrategyParams.from_dict(genomes[0 if args.agent == "best" else int(args.agent)]["params"])
    prepared = [prepare_symbol(s, float(cfg["evolution"]["train_fraction"])) for s in args.symbols or cfg["symbols"]]
    for seg in ("train", "val", "all"):
        r = evaluate(params, cfg, prepared, seg)
        print(f"[{seg:5}] zwrot {r['return_pct']:+.2f}% | max DD {r['max_dd_pct']:.2f}% | transakcje {r['trades']} "
              f"| win {r['win_rate']:.0f}% | fitness {r['fitness']:+.4f}")
        for sym, m in r["per_symbol"].items():
            print(f"        {sym}: zwrot {m['return_pct']:+.2f}% DD {m['max_dd_pct']:.2f}% transakcje {m['trades']}")


def cmd_research(cfg: dict, args) -> None:
    from trackbot.research import run

    path = run(cfg, args.stage, args.holdout, args.note or "", {"population": args.population,
               "generations": args.generations, "workers": args.workers}, args.force, args.family, args.use_sizing)
    print(open(path, encoding="utf-8").read())


def cmd_trend(cfg: dict, args) -> None:
    from trackbot.trend_live import run_trend_paper
    run_trend_paper(cfg)


def cmd_etf(cfg: dict, args) -> None:
    from trackbot import etf

    if not args.no_download:
        etf.download()
    m = etf.Market()
    if args.signal:
        print(etf.signal_now(m))
        return
    path = etf.report(m)
    print(open(path, encoding="utf-8").read())
    print(f"Zapisano: {path}")


def cmd_stocks(cfg: dict, args) -> None:
    from trackbot import stocks

    path = stocks.run_all()
    print(open(path, encoding="utf-8").read())
    print(f"Zapisano: {path}")


def cmd_bots(cfg: dict, args) -> None:
    from trackbot.bots import build_registry, list_bots
    from trackbot.research import FAMILIES
    from trackbot.sizing import Sizing

    if args.build:
        made = build_registry(cfg)
        print(f"Zapisano {len(made)} botów do {DATA_DIR / 'bots'}\n")
    bots = list_bots()
    if not bots:
        print("Brak botów – uruchom: python -m trackbot bots --build")
        return
    for b in bots:
        p = FAMILIES[b["family"]].from_dict(b["params"])
        print(f"{b['id']}\n  {p.describe()}\n  wielkość pozycji: {Sizing(**b['sizing']).label()}\n"
              f"  status: {b['status']}\n  pochodzenie: {b['origin']}\n")


def _run_engine(cfg: dict, controller, mode: str) -> None:
    from trackbot.engine import Engine

    engine = Engine(cfg, controller.build_agents(), mode, controller)
    try:
        asyncio.run(engine.run())
    except KeyboardInterrupt:
        log.info("Zatrzymano (Ctrl+C). Stan zapisany.")


def cmd_arena(cfg: dict, args) -> None:
    from trackbot.arena import ArenaController
    _run_engine(cfg, ArenaController(cfg), "arena")


def cmd_live(cfg: dict, args) -> None:
    from trackbot.arena import LiveController

    lc, s = cfg["live"], cfg["secrets"]
    problems = []
    if not lc["enabled"]:
        problems.append("ustaw live.enabled: true w config/config.yaml")
    if s["live_confirm"] != "TAK":
        problems.append("ustaw TRACKBOT_LIVE_CONFIRM=TAK w pliku .env")
    if not s["exchange_key"] or not s["exchange_secret"]:
        problems.append("uzupełnij BINANCE_API_KEY i BINANCE_API_SECRET w .env")
    if problems:
        sys.exit("Handel na żywo zablokowany:\n - " + "\n - ".join(problems))
    if not lc["testnet"]:
        log.warning("UWAGA: PRAWDZIWE PIENIĄDZE. Budżet max %s USDT. Kill switch: utwórz plik data/STOP",
                    lc["max_capital_usdt"])
    _run_engine(cfg, LiveController(cfg), "live")


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # polskie znaki w konsoli Windows (także --help)
        except (AttributeError, ValueError):
            pass
    p = argparse.ArgumentParser(prog="trackbot", description="Modularny bot tradingowy (krypto)")
    p.add_argument("--config", help="ścieżka do pliku YAML (domyślnie config/config.yaml)")
    p.add_argument("--log-level", default="INFO")
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("download", help="pobierz historię świec 1m z Binance")
    d.add_argument("--days", type=int, default=30)
    d.add_argument("--symbols", nargs="*")
    d.add_argument("--source", choices=["auto", "archive", "rest"], default="auto",
                   help="auto = archiwum ZIP (data.binance.vision) dla > 45 dni + REST dla końcówki")
    d.add_argument("--market", choices=["spot", "um"], default="spot", help="um = futures USDⓈ-M (+ funding)")
    d.add_argument("--interval", default="1m", help="np. 1m, 15m, 1h")
    d.add_argument("--start", help="data początkowa RRRR-MM-DD (zamiast --days)")

    a = sub.add_parser("analyze", help="raport sezonowości (godziny, dni, serie)")
    a.add_argument("--symbols", nargs="*")

    e = sub.add_parser("evolve", help="naucz populację botów na historii (algorytm ewolucyjny)")
    e.add_argument("--generations", type=int)
    e.add_argument("--population", type=int)
    e.add_argument("--workers", type=int)
    e.add_argument("--symbols", nargs="*")

    b = sub.add_parser("backtest", help="test strategii na historii")
    b.add_argument("--agent", default="best", help="best | default | numer z population.json")
    b.add_argument("--symbols", nargs="*")

    sub.add_parser("arena", help="boty na żywo na niby + ewolucja + panel")
    sub.add_parser("live", help="handel prawdziwymi pieniędzmi (lub testnet)")

    r = sub.add_parser("research", help="strategie long/short na futures: walk-forward i test na danych odłożonych")
    r.add_argument("--family", choices=["trend", "revert"], default="trend",
                   help="trend = wybicia z kanału, revert = powrót do średniej (wysoki %% wygranych)")
    r.add_argument("--stage", choices=["wfo", "sizing", "final", "all", "none"], default="all")
    r.add_argument("--holdout", action="store_true", help="ocena na danych odłożonych (max 3 próby wg protokołu)")
    r.add_argument("--use-sizing", action="store_true", help="przy --holdout: użyj wielkości pozycji z etapu sizing")
    r.add_argument("--note", help="opis wersji strategii zapisywany przy próbie holdout")
    r.add_argument("--force", action="store_true", help="pomiń limit prób holdout (zostanie zapisane w raporcie)")
    r.add_argument("--population", type=int)
    r.add_argument("--generations", type=int)
    r.add_argument("--workers", type=int)

    sub.add_parser("trend", help="boty long/short na żywo NA NIBY (futures, dane w czasie rzeczywistym, config trend.bots)")
    bo = sub.add_parser("bots", help="lista zapisanych botów (data/bots)")
    bo.add_argument("--build", action="store_true", help="zbuduj rejestr z wyników badań")
    et = sub.add_parser("etf", help="ETF na indeksy: kupno i trzymanie, trend 200 dni (1x/2x/3x), Dual Momentum")
    et.add_argument("--no-download", action="store_true", help="użyj zapisanych danych")
    et.add_argument("--signal", action="store_true", help="tylko dzisiejszy sygnał trendu 200 dni")
    sub.add_parser("stocks", help="momentum pojedynczych spółek S&P 500 (skład w czasie) i rotacja sektorów")

    args = p.parse_args()
    setup_logging(args.log_level)
    cfg = load_config(args.config)
    {"download": cmd_download, "analyze": cmd_analyze, "evolve": cmd_evolve, "backtest": cmd_backtest,
     "arena": cmd_arena, "live": cmd_live, "research": cmd_research, "trend": cmd_trend,
     "bots": cmd_bots, "etf": cmd_etf, "stocks": cmd_stocks}[args.cmd](cfg, args)
