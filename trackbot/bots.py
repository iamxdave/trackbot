"""Rejestr botów: każdy nauczony bot zapisany w data/bots/<id>.json (strategia, wielkość pozycji, pochodzenie, wyniki).

python -m trackbot bots           – lista botów
python -m trackbot bots --build   – zbuduj/odśwież rejestr z wyników badań (data/research, *_population.json)
"""
from __future__ import annotations

import json
import time

from trackbot.config import DATA_DIR
from trackbot.research import FAMILIES, load_params, population_path
from trackbot.sizing import Sizing

BOTS_DIR = DATA_DIR / "bots"


def bot_path(bot_id: str):
    return BOTS_DIR / f"{bot_id}.json"


def save_bot(bot_id: str, family: str, params: dict, sizing: Sizing, origin: str, status: str,
             results: dict | None = None) -> None:
    BOTS_DIR.mkdir(parents=True, exist_ok=True)
    bot_path(bot_id).write_text(json.dumps({
        "id": bot_id, "family": family, "params": params, "sizing": sizing.to_dict(), "origin": origin,
        "status": status, "results": results or {}, "saved": int(time.time()),
    }, indent=2), encoding="utf-8")


def load_bot(bot_id: str) -> tuple[str, object, Sizing, dict]:
    path = bot_path(bot_id)
    if not path.exists():
        raise SystemExit(f"Nie ma bota {bot_id} – lista: python -m trackbot bots (albo bots --build)")
    d = json.loads(path.read_text(encoding="utf-8"))
    return d["id"], FAMILIES[d["family"]].from_dict(d["params"]), Sizing(**d["sizing"]), d


def list_bots() -> list[dict]:
    if not BOTS_DIR.exists():
        return []
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(BOTS_DIR.glob("*.json"))]


def build_registry(cfg: dict) -> list[str]:
    rc = cfg["research"]
    base = float(rc["risk_per_trade"])
    research = DATA_DIR / "research"
    looks = json.loads((research / "holdout_looks.json").read_text(encoding="utf-8")) \
        if (research / "holdout_looks.json").exists() else []
    made = []

    def look_for(family: str, params: dict, sizing: dict | None) -> dict | None:
        for i, lk in enumerate(looks, 1):
            if lk.get("family", "trend") == family and lk["params"] == params and lk.get("sizing") == sizing:
                return {"proba": i, "kryteria": lk["result"], "holdout_czas_zwrot": lk["holdout_return"],
                        "monety_sredni_zwrot": lk["coins_avg"]}
        return None

    for family in FAMILIES:
        pop = population_path(family)
        if not pop.exists():
            continue
        genomes = json.loads(pop.read_text(encoding="utf-8"))["genomes"]
        for rank, g in enumerate(genomes[:5], 1):
            p = load_params(g, family).to_dict()
            fixed = Sizing(risk=base, max_leverage=float(rc["max_leverage"]))
            lk = look_for(family, p, None)
            if rank == 1 and lk:
                ok = all(lk["kryteria"].values())
                status = ("PRZESZEDŁ protokół (próba %d)" % lk["proba"]) if ok else \
                    "nie przeszedł: " + ", ".join(k for k, v in lk["kryteria"].items() if not v)
            elif rank == 1 and family == "revert":
                status = "odrzucony na DEV (K1 walk-forward niespełnione) – tylko do obserwacji"
            else:
                status = f"eksperymentalny: {rank}. miejsce w nauce, bez testu na danych odłożonych"
            bid = f"{family}-{'main' if rank == 1 else f'alt{rank}'}-r{base * 100:g}"
            save_bot(bid, family, p, fixed, f"{pop.name} (miejsce {rank})", status, {"dev": g.get("val")})
            made.append(bid)
            if rank == 1:
                sp = research / f"sizing_{family}.json"
                if sp.exists():
                    sz = Sizing(**json.loads(sp.read_text(encoding="utf-8"))["chosen"])
                    lk2 = look_for(family, p, sz.to_dict())
                    st = "eksperymentalny (wielkość pozycji z etapu sizing, bez testu na danych odłożonych)"
                    if lk2:
                        st = ("PRZESZEDŁ protokół" if all(lk2["kryteria"].values()) else
                              "nie przeszedł: " + ", ".join(k for k, v in lk2["kryteria"].items() if not v)) + \
                             f" (próba {lk2['proba']}, zwrot 2025–26 {lk2['holdout_czas_zwrot'] * 100:+.1f}%)"
                    bid2 = f"{family}-main-r{sz.risk * 100:g}" if sz.mode == "fixed" else f"{family}-main-{sz.mode}"
                    if bid2 != bid:
                        save_bot(bid2, family, p, sz, f"{pop.name} + {sp.name}", st)
                        made.append(bid2)
        wfo = research / f"wfo_{family}.json"
        if wfo.exists():
            for f in json.loads(wfo.read_text(encoding="utf-8")):
                y, m = f["test"][0][:4], int(f["test"][0][5:7])
                bid = f"{family}-wfo-{y}h{1 if m <= 6 else 2}"
                save_bot(bid, family, f["params"], Sizing(risk=base, max_leverage=float(rc["max_leverage"])),
                         f"{wfo.name} (nauczony przed {f['test'][0]})",
                         f"walk-forward: testowany tylko na półroczu {f['test'][0]} – {f['test'][1]}")
                made.append(bid)
    return made
