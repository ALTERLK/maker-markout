"""Verify annual P&L from matched minute fills and stress starting dates."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from acquire import ROOT
from adaptive import REFERENCE, build
from adaptive_study import BASELINE14, CHECK, RESULT, read_choice, slice_days
from archives import END, LOCK_DATE, SYMBOLS
from carry_data import CLOSE, calendar, offset
from delivery_book import BASE, run_all
from delivery_checks import reconstruct
from delivery_design import save
from delivery_evaluate import gap
from delivery_minutes import (
    CASES,
    combine,
    read_minutes,
    requested,
    sweep,
    verify_volume,
)
from delivery_minutes import OUT as EARLIER
from delivery_panel import PERP, SPOT, load_chain

OUT = ROOT / "evidence" / "adaptive_checks.json"
FIRST_2026 = offset(CHECK) * 24


def ledger(c, trace, style, endpoint):
    # Cash accounting without the remaining-funding trick in the replay.
    capital = 0.0
    inventory = defaultdict(int)
    last = 0
    frozen = None

    def value_before(i):
        return sum(n * 0.001 * c.legs[k].bars[i - 1, CLOSE] for k, n in inventory.items() if n)

    for h, minute, leg, lots, price in trace:
        if h < last:
            raise ValueError("Out of order")
        if h >= FIRST_2026 and frozen is None:
            capital -= inventory[PERP] * 0.001 * c.d.cashflow[last + 1 : FIRST_2026].sum()
            frozen = capital + value_before(FIRST_2026)
            last = FIRST_2026 - 1
        if h != last:
            capital -= inventory[PERP] * 0.001 * c.d.cashflow[last + 1 : h + 1].sum()
        last = h
        slip = style.delivery_slip if leg > 0 else style.slip
        fee = style.spot if leg == SPOT else style.future
        signed = lots * 0.001 * price * (1 + np.sign(lots) * slip * 1e-4)
        capital -= signed + abs(signed) * fee * 1e-4
        inventory[leg] += lots
    if any(inventory.values()) or frozen is None or last > endpoint:
        raise ValueError("No completed year split")
    return capital, capital - frozen


def matches(chains, books, minute, case, *, lagged_size=False):
    rows = []
    by_year = []
    for c, book in zip(chains, books, strict=True):
        trace = []
        row = sweep(c, book, minute, *case, executions=trace, lagged_size=lagged_size)
        rows.append(row)
        if row["complete"]:
            net, last_year = ledger(c, trace, case[-1], 24 * book.days[-1] + 23)
            np.testing.assert_allclose(
                net, row["basis"] + row["funding"] - row["fees"] - row["slip"], atol=1e-6, rtol=0
            )
            by_year.append(last_year)
    v = combine(rows)
    if v["complete"]:
        v["contribution_2026_pp"] = round(float(sum(by_year)) * 0.001, 6)
    return v


def audit(cache):
    tag = read_choice()
    panel = [load_chain(cache, a, True) for a in SYMBOLS]
    s = build(panel, LOCK_DATE)
    names = (tag, REFERENCE, BASELINE14, "perpetual", "longest")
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
        for n in (REFERENCE, "perpetual", "longest"):
            if {k: v for k, v in result[n].items() if k != "contribution_2026_pp"} != old["sensitivity"][
                label
            ][n]:
                raise ArithmeticError("Minute benchmark changed")
        execution[label] = result
        print(
            label,
            {n: (row.get("return_pct"), row.get("contribution_2026_pp")) for n, row in result.items()},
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
