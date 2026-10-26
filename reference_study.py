"""Test term selection under equal capital and identical trade frictions."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from acquire import ROOT, sha
from adaptive import CONTROLS, REFERENCE
from adaptive import build as previous
from adaptive_study import CHECK, FIRST, HURDLE, audit_old, review, slice_days
from adaptive_study import RESULT as CORRECTION
from archives import DEV, END, LOCK_DATE, SYMBOLS, TEST
from carry_data import VALID, calendar, offset
from delivery_book import BASE, run_all
from delivery_design import STRESS, save
from delivery_evaluate import SCENARIOS, paired, periods
from delivery_panel import load_chain
from reference_data import registry
from reference_model import CONTRASTS, HOME, MODEL, PLAIN, build
from reference_panel import load_reference

DESIGN = ROOT / "evidence" / "reference_design.json"
RESULT = ROOT / "evidence" / "reference.json"
COMPARISONS = (REFERENCE, PLAIN, HOME, "fast", "average_trailing7", "longest", "perpetual")
MAIN = (MODEL, *COMPARISONS)
FIELD = (*CONTRASTS, "fast", *CONTROLS)


def signals(panel, feeds, start):
    s = build(panel, feeds, start)
    before = previous(panel, start)
    if list(s.days) != list(before.days):
        raise ValueError("Changed evaluation dates")
    s.values.update(before.values)
    return s


def row(b, n):
    r = review(b, n)
    del r["vs_same_window_pp"]
    r["vs_no_fit_pp"] = round(float((b[n][0].daily - b[PLAIN][0].daily).sum()) / 1000, 6)
    return r


def summary(books):
    return {n: row(books, n) for n in books}


def design(panel, feeds):
    if any(c.d.n != offset(LOCK_DATE) for c in panel):
        raise ValueError("Development boundary crossed")
    s = signals(panel, feeds, FIRST)
    records = {}
    for first, last, how, label in [
        *((date(y, 1, 1), date(y + 1, 1, 1), BASE, str(y)) for y in (2022, 2023, 2024)),
        (VALID, LOCK_DATE, BASE, "joint"),
        (VALID, LOCK_DATE, STRESS, "adverse"),
    ]:
        rows = run_all(panel, slice_days(s, first, last), FIELD, how)
        records[label] = summary(rows)
    return dict(
        chosen=MODEL,
        benchmark=REFERENCE,
        source_digest=sha(registry(DEV)),
        comparisons=records,
        windows=s.vintages,
        errors=s.accuracy,
    )


def check_design():
    info = json.loads(DESIGN.read_text(encoding="utf8"))
    if (
        info["chosen"] != MODEL
        or info["benchmark"] != REFERENCE
        or info["source_digest"] != sha(registry(DEV))
    ):
        raise ValueError("Development record mismatch")


def success(comps, stress):
    m = comps[REFERENCE]
    return all(
        [
            m["excess_pp"] >= HURDLE,
            m["by_year_pp"]["2026"] > 0,
            comps[PLAIN]["excess_pp"] > 0,
            stress[MODEL]["vs_28_pp"] > 0,
        ]
    )


def evaluate(panel, feeds):
    check_design()
    if any(c.d.n != offset(END) for c in panel):
        raise ValueError("Unexpected last month")
    s = signals(panel, feeds, LOCK_DATE)
    base = run_all(panel, s, FIELD)
    audit_old(base)
    old = json.loads(CORRECTION.read_text(encoding="utf8"))["cases"]["base"]
    for n in ("fast", *CONTROLS):
        if review(base, n) != old[n]:
            raise ArithmeticError(f"Prior result not reproduced for {n}")
    cases = {"base": summary(base)}
    for label, cost in SCENARIOS.items():
        if label != "base":
            cases[label] = summary(run_all(panel, s, (*MAIN, "same_window28"), cost))
    cases["restart_2026"] = summary(run_all(panel, slice_days(s, CHECK, END), (*MAIN, "same_window28")))
    b = base[MODEL][0]
    comps = {n: paired(b, base[n][0], s.days) for n in COMPARISONS}
    data = {}
    for name, (book, _) in base.items():
        mask = book.days >= offset(CHECK)
        data[name] = {
            "2025": round(float(book.daily[~mask].sum()) / 1000, 6),
            "2026": round(float(book.daily[mask].sum()) / 1000, 6),
        }
    return dict(
        chosen=MODEL,
        benchmark=REFERENCE,
        days=len(s.days),
        first=str(calendar(s.days[0])),
        last=str(calendar(s.days[-1])),
        source_digest=sha(registry(TEST)),
        design_digest=sha(DESIGN),
        cases=cases,
        contributions_pp=data,
        comparisons=comps,
        hurdle_pp=HURDLE,
        passed=success(comps, cases["adverse"]),
        windows=s.vintages,
        errors=s.accuracy,
        monthly=periods(s.days, base, MODEL),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("task", choices=("design", "evaluate"))
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--initial", action="store_true")
    a = p.parse_args()
    test = a.task == "evaluate"
    panel = [load_chain(a.cache, s, test) for s in SYMBOLS]
    feeds = load_reference(a.cache, test)
    record = evaluate(panel, feeds) if test else design(panel, feeds)
    save(RESULT if test else DESIGN, record, a.initial)
    if test:
        print(record["passed"], record["comparisons"][REFERENCE])
    else:
        print(record["chosen"], record["errors"]["matched"])


if __name__ == "__main__":
    main()
