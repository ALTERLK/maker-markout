"""A fixed participation grid and prior-minute order sizing on the unchanged hedge schedules."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from acquire import ROOT
from adaptive import REFERENCE
from adaptive_audit import matches
from archives import LOCK_DATE, SYMBOLS
from delivery_book import BASE, run_all
from delivery_design import save
from delivery_minutes import read_minutes, requested, verify_volume
from delivery_panel import load_chain
from position_only import NAME
from position_only import OUT as PRIOR
from positioning_study import STUDY

OUT = ROOT / "evidence" / "participation.json"
POLICIES = (NAME, REFERENCE)
GRID = tuple(i / 4 for i in range(1, 21)) + (7.5, 10.0, 15.0, 20.0)


def audit(cache):
    previous = json.loads(PRIOR.read_text(encoding="utf8"))
    panel = [load_chain(cache, a, True) for a in SYMBOLS]
    scores = STUDY.signals(panel, STUDY.get_feeds(cache, True), LOCK_DATE)
    books = run_all(panel, scores, POLICIES)
    minutes = read_minutes(cache, requested(panel, books, POLICIES))
    verify_volume(panel, books, minutes, POLICIES)

    def execute(name, cap, lag, style="vwap", closing=1):
        return matches(
            panel, books[name][1], minutes, (cap / 100, closing, style, BASE), lagged_size=lag
        )

    summary = {}
    for lag in (False, True):
        label = "previous_minute" if lag else "same_minute"
        records = {}
        minimum = {}
        for pct in GRID:
            row = {n: execute(n, pct, lag) for n in POLICIES}
            for name, r in row.items():
                if r["complete"] and name not in minimum:
                    minimum[name] = pct
                if not lag and pct in (1.0, 5.0, 10.0):
                    prior = {1.0: "one_pct", 5.0: "close_01", 10.0: "ten_pct"}[pct]
                    if r != previous["minute"][prior][name]:
                        raise ArithmeticError("Published capacity changed")
            records[str(pct)] = row
        stress = {n: execute(n, 5.0, lag, "adverse") for n in POLICIES}
        late = {n: execute(n, 5.0, lag, closing=23) for n in POLICIES}
        summary[label] = {
            "first_complete_pct": minimum,
            "curve": records,
            "adverse_5pct": stress,
            "late_5pct": late,
        }
        print(label, minimum, flush=True)
        for k in ("1.0", "5.0", "10.0"):
            print(k, {n: r.get("return_pct") for n, r in records[k].items()}, flush=True)
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--initial", action="store_true")
    a = p.parse_args()
    save(OUT, audit(a.cache), a.initial)
