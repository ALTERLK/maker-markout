"""Record the complete development comparison before reading delivery evaluation data."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

from acquire import ROOT
from archives import LOCK_DATE, SYMBOLS
from carry_data import VALID, calendar, offset
from carry_model import prediction_report
from delivery_book import BASE, Friction, report, run_all
from delivery_model import METHODS, RULES, forecast
from delivery_panel import load_chain
from delivery_spread import add_relative, signals

DESIGN = ROOT / "evidence" / "delivery_design.json"
RESULT = ROOT / "evidence" / "delivery.json"
PRIMARY = "perpetual"
STRESS = Friction(slip=5, delivery_slip=10, lag=2)
CANDIDATES = tuple(
    prefix + m
    for prefix in ("", "spread_", "cap_", "average_", "confirm_", "hold_", "weekly_")
    for m in METHODS
)
CONTROLS = (
    *RULES,
    "longest",
    *(p + suffix for p in ("hold_", "weekly_", "average_") for suffix in ("trailing28", "trailing91")),
)


def build(panel, start):
    return signals(panel, add_relative(panel, forecast(panel, start)))


def measures(rows, tag):
    b, sub = rows[tag]
    control, ref = rows[PRIMARY]
    diff = b.daily - control.daily
    split = offset(date(2024, 1, 1)) - b.days[0]
    change = [round(float(x.daily.sum() - y.daily.sum()), 6) for x, y in zip(sub, ref, strict=True)]
    bins = {}
    for day, x in zip(b.days, diff, strict=True):
        key = str(calendar(day))[:7]
        bins[key] = bins.get(key, 0.0) + x
    return dict(
        **report(b),
        excess=round(float(diff.sum()), 6),
        by_asset_excess=change,
        by_year_excess=[round(float(part.sum()), 6) for part in (diff[:split], diff[split:])],
        ex_top_month=round(float(diff.sum() - max(bins.values())), 6),
    )


def rank(a, b, ref):
    # USDT on 100k. Charge half the extra marked peak-to-trough loss.
    return round(
        min(a["excess"], b["excess"]) - 500 * max(a["mark_dd_pct"] - ref["mark_dd_pct"], 0.0), 6
    )


def select(rows):
    ranked = {}
    for name in CANDIDATES:
        a, b = rows[name]["base"], rows[name]["adverse"]
        if min(a["by_asset_excess"]) > 0 and a["switches"] >= 8:
            ranked[name] = rank(a, b, rows[PRIMARY]["base"])
    if not ranked:
        raise RuntimeError("No development candidate met the activity and breadth screens")
    return max(ranked, key=ranked.get), ranked


def design(panel):
    if any(p.d.n != offset(LOCK_DATE) for p in panel):
        raise ValueError("Development cannot include the new observation window")
    f = build(panel, VALID)
    methods = (*CONTROLS, *CANDIDATES)
    rows = {k: {} for k in methods}
    for label, friction in (("base", BASE), ("adverse", STRESS)):
        simulations = run_all(panel, f, methods, friction)
        for name, row in rows.items():
            row[label] = measures(simulations, name)
    selected, ranked = select(rows)
    return dict(
        first=str(VALID),
        through=str(calendar(f.days[-1])),
        days=len(f.days),
        screens=ranked,
        selected=selected,
        comparison=rows,
        vintages=f.vintages,
        funding_bp_day={
            k: prediction_report(f.values[k], f.actual) for k in (*METHODS, "trailing28", "trailing91")
        },
    )


def save(path, data, initial):
    if initial:
        with path.open("x", encoding="utf8", newline="\n") as f:
            json.dump(data, f, sort_keys=True, indent=2, allow_nan=False)
            f.write("\n")
    elif json.loads(path.read_text(encoding="utf8")) != data:
        raise ValueError(f"Reproduction failed for {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "local")
    parser.add_argument("--initial", action="store_true")
    args = parser.parse_args()
    spec = design([load_chain(args.cache, s) for s in SYMBOLS])
    print(spec["selected"], spec["screens"])
    save(DESIGN, spec, args.initial)


if __name__ == "__main__":
    main()
