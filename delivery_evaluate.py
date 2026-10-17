"""Evaluate the fixed hedge choice and report all benchmarks, including adverse cases."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from acquire import ROOT, sha
from archives import END, LOCK_DATE, SYMBOLS
from carry import RESULT as PREVIOUS
from carry import block_interval
from carry_book import BOOK
from carry_data import calendar, offset
from carry_model import prediction_report
from delivery_book import BASE, Friction, report, run_all
from delivery_design import DESIGN, PRIMARY, RESULT, STRESS, build, save, select
from delivery_model import METHODS
from delivery_panel import load_chain

CHECKS = (
    "perpetual",
    "near",
    "far",
    "longest",
    "average_trailing28",
    "average_trailing91",
    "trailing28",
    "trailing91",
    "ridge",
    "spread_ridge",
)
SCENARIOS = {
    "base": BASE,
    "later": Friction(lag=2),
    "double_fees": Friction(spot=20, future=10),
    "high_slip": Friction(slip=5, delivery_slip=10),
    "adverse": STRESS,
    "severe": Friction(spot=20, future=10, slip=10, delivery_slip=20, lag=2),
}
THRESHOLD = 0.5


def locked():
    spec = json.loads(DESIGN.read_text(encoding="utf8"))
    selected, screened = select(spec["comparison"])
    if spec["screens"] != screened or spec["selected"] != selected or selected != "average_ridge":
        raise ValueError("Changed model selection")
    return selected


def pct(x):
    return round(float(x) * 100 / BOOK, 6)


def gap(a, b):
    return pct((a.daily - b.daily).sum())


def periods(days, rows, name):
    lookup = {}
    for i, d in enumerate(days):
        lookup.setdefault(str(calendar(d))[:7], []).append(i)
    b = rows[name][0]
    out = []
    for month, idx in lookup.items():
        sums = {
            k: round(float(getattr(b, k)[idx].sum()), 6) for k in ("funding", "basis", "fees", "slip")
        }
        net = {k: round(float(pair[0].daily[idx].sum()), 6) for k, pair in rows.items()}
        out.append(dict(month=month, days=len(idx), pnl=net, **sums))
    return out


def paired(b, other, days):
    delta = b.daily - other.daily
    group = {}
    for d, val in zip(days, delta, strict=True):
        key = str(calendar(d))[:7]
        group[key] = group.get(key, 0.0) + val
    out = {}
    for y in sorted({k[:4] for k in group}):
        out[y] = pct(sum(v for k, v in group.items() if k.startswith(y)))
    return dict(
        excess_pp=pct(delta.sum()),
        by_year_pp=out,
        winning_months=sum(int(v > 1e-6) for v in group.values()),
        tied_months=sum(int(abs(v) <= 1e-6) for v in group.values()),
        ex_top_month_pp=pct(delta.sum() - max(group.values())),
        paired_bands_pp={str(h): block_interval(delta, length=h) for h in (28, 56, 91)},
    )


def evaluate(panel):
    name = locked()
    if any(c.d.n != offset(END) for c in panel):
        raise ValueError("Incorrect calendar")
    f = build(panel, LOCK_DATE)
    base = run_all(panel, f, (name, *CHECKS))
    primary, passive = base[name][0], base[PRIMARY][0]
    prior = json.loads(PREVIOUS.read_text(encoding="utf8"))
    np.testing.assert_allclose(
        passive.daily.sum(), prior["controls"]["always"]["net"], atol=1e-6, rtol=0
    )
    comparisons = {k: paired(primary, base[k][0], f.days) for k in CHECKS}
    cases = {}
    for k, scenario in SCENARIOS.items():
        books = (
            base
            if k == "base"
            else run_all(panel, f, (name, PRIMARY, "near", "far", "longest"), scenario)
        )
        cases[k] = {j: report(books[j][0]) for j in (name, PRIMARY, "near", "far", "longest")}
        cases[k]["excess_pp"] = gap(books[name][0], books[PRIMARY][0])
    summaries = {k: report(v[0]) for k, v in base.items()}
    sleeves = {s: {k: report(v[1][i]) for k, v in base.items()} for i, s in enumerate(SYMBOLS)}
    net_gap = gap(primary, passive)
    vol = primary.dated_volume.sum()
    return dict(
        selected=name,
        design_sha=sha(DESIGN),
        period=[str(calendar(f.days[i])) for i in (0, -1)],
        days=len(f.days),
        materiality_pp=THRESHOLD,
        clears_threshold=bool(net_gap >= THRESHOLD and cases["adverse"]["excess_pp"] > 0),
        adverse_gap_pp=cases["adverse"]["excess_pp"],
        extra_dated_cost_headroom_bp=round(float((primary.daily - passive.daily).sum() / vol * 1e4), 5)
        if vol
        else None,
        summary=summaries,
        sleeves=sleeves,
        comparisons=comparisons,
        stress=cases,
        monthly=periods(f.days, base, name),
        vintages=f.vintages,
        funding_bp_day={
            k: prediction_report(f.values[k], f.actual) for k in (*METHODS, "trailing28", "trailing91")
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "local")
    parser.add_argument("--initial", action="store_true")
    args = parser.parse_args()
    selected = locked()
    outcome = evaluate([load_chain(args.cache, s, evaluation=True) for s in SYMBOLS])
    print(selected, outcome["summary"][selected])
    print(outcome["comparisons"][PRIMARY], outcome["clears_threshold"])
    save(RESULT, outcome, args.initial)


if __name__ == "__main__":
    main()
