"""Measure volume limits with matched minute fills and check each hourly ledger."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from acquire import ROOT
from adaptive import REFERENCE
from adaptive_audit import OUT as EARLIER
from adaptive_audit import matches
from adaptive_study import slice_days
from archives import END, LOCK_DATE, SYMBOLS
from carry_data import calendar
from delivery_book import BASE, run_all
from delivery_checks import reconstruct
from delivery_design import save
from delivery_evaluate import gap
from delivery_minutes import CASES, read_minutes, requested, verify_volume
from delivery_panel import load_chain
from reference_model import MODEL
from reference_panel import load_reference
from reference_study import MAIN, RESULT, check_design, signals

OUT = ROOT / "evidence" / "reference_checks.json"


def audit(cache):
    check_design()
    tag = MODEL
    panel = [load_chain(cache, a, True) for a in SYMBOLS]
    s = signals(panel, load_reference(cache, True), LOCK_DATE)
    names = MAIN
    books = run_all(panel, s, names)
    published = json.loads(RESULT.read_text(encoding="utf8"))
    old = json.loads(EARLIER.read_text(encoding="utf8"))
    total = 0
    for name, (b, parts) in books.items():
        if abs(b.daily.sum() - published["cases"]["base"][name]["net"]) > 1e-6:
            raise ArithmeticError("Inconsistent hourly result")
        for c, leg in zip(panel, parts, strict=True):
            total += reconstruct(c, leg, BASE)[0]
    minute = read_minutes(cache, requested(panel, books, names))
    peak = verify_volume(panel, books, minute, names)
    execution = {}
    for label, case in CASES.items():
        result = {n: matches(panel, books[n][1], minute, case) for n in names}
        for n in (REFERENCE, "perpetual", "longest", "fast"):
            if result[n] != old["minute"][label][n]:
                raise ArithmeticError("Minute benchmark changed")
        execution[label] = result
        print(
            label,
            {
                n: (row.get("return_pct"), row.get("contribution_2026_pp"))
                for n, row in result.items()
                if n in (MODEL, REFERENCE)
            },
            flush=True,
        )
    starts = []
    for day in s.days:
        when = calendar(day)
        if when.day != 1:
            continue
        rows = run_all(panel, slice_days(s, when, END), (tag, REFERENCE))
        starts.append(
            dict(
                first=str(when),
                days=len(rows[tag][0].days),
                gap_pp=gap(rows[tag][0], rows[REFERENCE][0]),
            )
        )
    return dict(hourly_pairs=total, peak_share_pct=peak, minute=execution, restarts=starts)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "local")
    parser.add_argument("--initial", action="store_true")
    a = parser.parse_args()
    save(OUT, audit(a.cache), a.initial)


if __name__ == "__main__":
    main()
