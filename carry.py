"""Freeze the validation choice or evaluate it on the next contiguous history."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

from acquire import ROOT
from archives import LOCK_DATE, SYMBOLS
from carry_book import BOOK, Costs, stats
from carry_data import calendar, load
from carry_model import CONTROL, GATES, forecasts, prediction_report, simulate, validate

LOCK = ROOT / "evidence" / "carry_design.json"
RESULT = ROOT / "evidence" / "carry.json"
SCENARIOS = {
    "base": Costs(),
    "both_legs_5bp": Costs(slip_bp=5),
    "both_legs_10bp": Costs(slip_bp=10),
    "double_fees": Costs(spot_bp=20, perp_bp=10),
    "one_hour_later": Costs(delay=2),
    "half_positive_receipts": Costs(receipt=0.5),
    "joint": Costs(slip_bp=5, delay=2, receipt=0.5),
}


def block_interval(x, *, length=28, reps=10000):
    """Resample the same calendar for all sleeves. Cumulative % of starting capital."""
    rng = np.random.default_rng(1501)
    n = len(x)
    samples = np.empty(reps)
    for a in range(0, reps, 250):
        stop = min(a + 250, reps)
        starts = rng.integers(0, n, (stop - a, (n + length - 1) // length))
        indices = (starts[:, :, None] + np.arange(length)) % n
        samples[a:stop] = x[indices.reshape(stop - a, -1)[:, :n]].sum(axis=1) * 100 / BOOK
    return [round(float(v), 6) for v in np.quantile(samples, [0.025, 0.975])]


def periods(b, controls):
    months = {}
    for i, day in enumerate(b.days):
        key = calendar(day).isoformat()[:7]
        months.setdefault(key, []).append(i)
    changes = {k: v.changes() for k, v in controls.items()}
    net = b.changes()
    return [
        dict(
            month=k,
            days=len(rows),
            net=round(float(net[rows].sum()), 6),
            **{
                f: round(float(getattr(b, f)[rows].sum()), 6)
                for f in ("funding", "basis", "fees", "slip", "volume")
            },
            **{f: round(float(vec[rows].sum()), 6) for f, vec in changes.items()},
        )
        for k, rows in months.items()
    ]


def evaluate(panel, locked):
    spec = locked["selected"]
    name = spec["model"]
    gate = (spec["entry"], spec["exit"])
    days, signals, labels, windows = forecasts(panel, LOCK_DATE, (name,))
    cases = {}
    for case, cost in SCENARIOS.items():
        base, legs = simulate(panel, days, signals[name], gate, cost)
        passive, _ = simulate(panel, days, signals["always"], GATES[0], cost)
        cases[case] = dict(ml=stats(base), always=stats(passive))
    b, sleeves = simulate(panel, days, signals[name], gate)
    comps = {
        tag: simulate(panel, days, signals[tag], GATES[0])[0] for tag in ("always", CONTROL, "cash")
    }
    summary = stats(b)
    differences = {k: b.changes() - v.changes() for k, v in comps.items()}
    intervals = {
        k: {str(n): block_interval(v, length=n) for n in (28, 56)} for k, v in differences.items()
    }
    # At fixed sizes: gross less fees per two-leg turnover, for an approximate slippage limit.
    volume = summary["volume"]
    limit = (summary["funding"] + summary["basis"] - summary["fees"]) * 1e4 / volume if volume else None
    return dict(
        period=[str(calendar(days[0])), str(calendar(days[-1]))],
        days=len(days),
        selected=spec,
        aggregate=summary,
        controls={k: stats(v) for k, v in comps.items()},
        sleeves={k: stats(v) for k, v in zip(SYMBOLS, sleeves, strict=True)},
        windows=windows,
        inputs={d.symbol: d.audit for d in panel},
        estimates={tag: prediction_report(signals[tag], labels) for tag in (name, CONTROL)},
        stress=cases,
        monthly=periods(b, comps),
        paired_bands_pct=intervals,
        reference_break_even_slip_bp=None if limit is None else round(limit, 5),
    )


def persist(path, obj, initial):
    text = json.dumps(obj, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if initial:
        with path.open("x", encoding="utf8", newline="\n") as f:
            f.write(text)
    elif text != path.read_text(encoding="utf8"):
        raise ValueError(f"Reproduction differs for {path.name}")
    print(path.name, "written" if initial else "verified")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("stage", choices=("design", "evaluate"))
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument(
        "--initial", action="store_true", help="Create the original snapshot. Never overwrite it."
    )
    args = p.parse_args()
    test = args.stage == "evaluate"
    panel = [load(args.cache, sym, evaluation=test) for sym in SYMBOLS]
    if test:
        spec = json.loads(LOCK.read_text(encoding="utf8"))
        report = evaluate(panel, spec)
        print(report["aggregate"])
        persist(RESULT, report, args.initial)
    else:
        spec = validate(panel)
        print(spec["selected"])
        persist(LOCK, spec, args.initial)


if __name__ == "__main__":
    main()
