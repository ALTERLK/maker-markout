"""Can mechanically slowing the original funding rule replicate the lower turnover?"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from acquire import ROOT
from adaptive import REFERENCE
from adaptive_audit import matches
from archives import LOCK_DATE, SYMBOLS
from delivery_book import run_all
from delivery_design import save
from delivery_minutes import CASES, read_minutes, requested, verify_volume
from participation import OUT as PARTICIPATION
from position_only import NAME, details
from position_only import OUT as FROZEN
from positioning_model import HAIRCUT
from positioning_study import STUDY

OUT = ROOT / "evidence" / "turnover.json"
CONTROLS = {"reduced": (False, HAIRCUT), "monday": (True, 1.0), "monday_reduced": (True, HAIRCUT)}
METHODS = (NAME, REFERENCE, *CONTROLS)


def slower(rule, weekly, factor):
    """Keep contract ordering. Discount the benefit, leaving actual costs unchanged."""
    if not 0 < factor <= 1:
        raise ValueError("Expected a reduction or unity")
    scaled = {key: factor * value for key, value in rule.items()}
    return ("weekly", scaled) if weekly else scaled


def attribution(first, other):
    """Sensitivity to a proportional rebate on recorded fees and slippage, with orders fixed."""

    def cost(b):
        return b["fees"] + b["slip"]

    saved = cost(other) - cost(first)
    gross = sum(first[k] - other[k] for k in ("basis", "funding"))
    parity = -gross / saved if abs(saved) > 1e-8 else None
    if abs(gross + saved - first["net"] + other["net"]) > 1e-4:
        raise ValueError("Cash mismatch")
    return dict(
        gross_gap=round(gross, 6),
        saved_cost=round(saved, 6),
        parity_cost_fraction=round(parity, 6) if parity is not None and 0 <= parity <= 1 else None,
        net_gap_at_half_cost=round(gross + 0.5 * saved, 6),
    )


def run(cache):
    from delivery_panel import load_chain

    panel = [load_chain(cache, s, True) for s in SYMBOLS]
    sig = STUDY.signals(panel, STUDY.get_feeds(cache, True), LOCK_DATE)
    for key, spec in CONTROLS.items():
        sig.values[key] = [[slower(rule, *spec) for rule in asset] for asset in sig.values[REFERENCE]]
    books = run_all(panel, sig, METHODS)
    hourly = details(books)
    old = json.loads(FROZEN.read_text(encoding="utf8"))["cases"]["base"]
    prior = json.loads(PARTICIPATION.read_text(encoding="utf8"))["previous_minute"]["curve"]["5.0"]
    tape = read_minutes(cache, requested(panel, books, METHODS))
    verify_volume(panel, books, tape, METHODS)
    fills = {k: matches(panel, books[k][1], tape, CASES["close_01"], lagged_size=True) for k in METHODS}
    for k in (NAME, REFERENCE):
        if hourly[k] != old[k] or fills[k] != prior[k]:
            raise ValueError("Frozen strategy changed")
    return dict(
        hourly=hourly,
        previous_minute_5pct=fills,
        relative_to_28={k: attribution(hourly[k], hourly[REFERENCE]) for k in METHODS if k != REFERENCE},
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cache", type=Path, default=ROOT / "local")
    cli.add_argument("--initial", action="store_true")
    arg = cli.parse_args()
    output = run(arg.cache)
    save(OUT, output, arg.initial)
    for tag, book in output["hourly"].items():
        print(
            tag,
            book["return_pct"],
            book["switches"],
            book["by_year_pp"]["2026"],
            output["previous_minute_5pct"][tag].get("return_pct"),
        )
