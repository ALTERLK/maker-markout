"""Fixed monthly residual model contest. The prior is the original 28-day rule."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from acquire import ROOT, sha
from adaptive import CANDIDATES, CONTROLS, REFERENCE, Signals, build
from archives import END, LOCK_DATE, SYMBOLS
from carry_data import VALID, calendar, offset
from delivery_book import BASE, report, run_all
from delivery_design import RESULT as PREVIOUS
from delivery_design import STRESS, save
from delivery_evaluate import SCENARIOS, paired, periods
from delivery_panel import load_chain

DESIGN = ROOT / "evidence" / "adaptive_design.json"
RESULT = ROOT / "evidence" / "adaptive.json"
FIRST = date(2022, 1, 1)
CHECK = date(2026, 1, 1)
BASELINE14 = "same_window28"
HURDLE = 0.50


def slice_days(s, start, stop):
    a = offset(start) - int(s.days[0])
    z = offset(stop) - int(s.days[0])
    if not 0 <= a < z <= len(s.days):
        raise ValueError("Outside score range")
    return Signals(s.days[a:z], {k: [v[a:z] for v in vs] for k, vs in s.values.items()}, [], {})


def delta(u, v):
    return round(float(100 * (u.daily.sum() - v.daily.sum()) / u.initial), 6)


def review(books, tag):
    b, sub = books[tag]
    ref, assets = books[REFERENCE]
    excess = b.daily - ref.daily
    months = {}
    annual = {}
    for day, value in zip(b.days, excess, strict=True):
        key = str(calendar(day))[:7]
        months[key] = months.get(key, 0.0) + value
        annual[key[:4]] = annual.get(key[:4], 0.0) + value
    return {
        **report(b),
        "vs_28_pp": delta(b, ref),
        "vs_same_window_pp": delta(b, books[BASELINE14][0]),
        "year_pp": {k: round(float(x * 0.001), 6) for k, x in annual.items()},
        "ex_best_month_pp": round(float((sum(months.values()) - max(months.values())) * 0.001), 6),
        "sleeve_pp": {
            k: round(float((x.daily - y.daily).sum() * 0.001), 6)
            for k, x, y in zip(SYMBOLS, sub, assets, strict=True)
        },
    }


def score(a, b):
    # Development selection only. Penalise sensitivity to a single strong month.
    return min(a["ex_best_month_pp"], b["ex_best_month_pp"])


def select(rows):
    scores = {tag: score(rows["base"][tag], rows["adverse"][tag]) for tag in CANDIDATES}
    return max(scores, key=scores.get), scores


def design(chains):
    if any(c.d.n != offset(LOCK_DATE) for c in chains):
        raise ValueError("Later data in development")
    signal = build(chains, FIRST)
    entries = {}
    for k, start, end, how in [
        ("base", VALID, LOCK_DATE, BASE),
        ("adverse", VALID, LOCK_DATE, STRESS),
        ("early", FIRST, VALID, BASE),
    ]:
        scores = slice_days(signal, start, end)
        books = run_all(chains, scores, (*CANDIDATES, *CONTROLS), how)
        entries[k] = {tag: review(books, tag) for tag in books}
    best, ranks = select(entries)
    return dict(
        comparison=entries,
        chosen=best,
        ranking=ranks,
        windows=signal.vintages,
        errors=signal.accuracy,
        reference=REFERENCE,
        development_end=str(calendar(chains[0].d.n - 1)),
    )


def read_choice():
    spec = json.loads(DESIGN.read_text(encoding="utf8"))
    tag, ranks = select(spec["comparison"])
    if tag != spec["chosen"] or tag != "fast" or spec["ranking"] != ranks:
        raise ValueError("Development lock changed")
    return tag


def audit_old(base):
    # Compare every existing control to the previous publication, to the last stored decimal.
    old = json.loads(PREVIOUS.read_text(encoding="utf8"))
    for label in (REFERENCE, "perpetual", "trailing28", "longest", "near", "far", "average_trailing91"):
        if report(base[label][0]) != old["summary"][label]:
            raise ArithmeticError(f"Historical benchmark changed: {label}")


def evaluate(chains):
    if any(c.d.n != offset(END) for c in chains):
        raise ValueError("Unexpected end")
    tag = read_choice()
    s = build(chains, LOCK_DATE)
    base = run_all(chains, s, (tag, *CONTROLS, *[m for m in CANDIDATES if m != tag]))
    audit_old(base)
    early = slice_days(s, CHECK, END)
    primary = (tag, REFERENCE, BASELINE14, "perpetual", "longest")
    cases = {}
    for case in ("base", "adverse", "severe", "double_fees", "later", "high_slip", "restart_2026"):
        if case == "base":
            out = base
        elif case == "restart_2026":
            out = run_all(chains, early, primary)
        else:
            out = run_all(chains, s, primary, SCENARIOS[case])
        cases[case] = {n: review(out, n) for n in out}
    b = base[tag][0]
    comps = {
        k: paired(b, base[k][0], s.days)
        for k in (REFERENCE, BASELINE14, "perpetual", "longest", "average_trailing7")
    }
    last = early.days[0] - s.days[0]
    annual = {n: round(float(book.daily[last:].sum() / 1000), 6) for n, (book, _) in base.items()}
    passed = bool(
        comps[REFERENCE]["excess_pp"] >= HURDLE
        and comps[REFERENCE]["by_year_pp"]["2026"] > 0
        and comps[BASELINE14]["excess_pp"] > 0
        and cases["adverse"][tag]["vs_28_pp"] > 0
    )
    return dict(
        chosen=tag,
        reference=REFERENCE,
        spec_digest=sha(DESIGN),
        days=len(s.days),
        cases=cases,
        contribution_2026_pp=annual,
        comparisons=comps,
        passed=passed,
        hurdle_pp=HURDLE,
        errors=s.accuracy,
        windows=s.vintages,
        monthly=periods(s.days, base, tag),
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("task", choices=("design", "evaluate"))
    cli.add_argument("--cache", type=Path, default=ROOT / "local")
    cli.add_argument("--initial", action="store_true")
    a = cli.parse_args()
    test = a.task == "evaluate"
    panel = [load_chain(a.cache, s, evaluation=test) for s in SYMBOLS]
    record = evaluate(panel) if test else design(panel)
    save(RESULT if test else DESIGN, record, a.initial)
    print(record["chosen"], record.get("passed", record.get("ranking")))


if __name__ == "__main__":
    main()
