"""Post-selection audit of the positioning-only correction, keeping the original policy frozen."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from acquire import ROOT
from adaptive import REFERENCE
from adaptive_audit import matches
from adaptive_study import CHECK, slice_days
from archives import END, LOCK_DATE, SYMBOLS
from carry_data import calendar, offset
from delivery_book import BASE, report, run_all
from delivery_checks import reconstruct
from delivery_design import save
from delivery_evaluate import SCENARIOS, gap, paired
from delivery_minutes import CASES, read_minutes, requested, verify_volume
from delivery_panel import load_chain
from positioning_model import HOME, MODEL, PLAIN
from positioning_study import STUDY

NAME = "position_only"
OUT = ROOT / "evidence" / "position_only.json"
NAMES = (NAME, REFERENCE, MODEL, PLAIN, HOME, "longest", "perpetual")
BOUND = offset(CHECK)


def details(rows):
    out = {}
    for key, (b, sub) in rows.items():
        a = float(b.daily[b.days < BOUND].sum()) / 1000
        z = float(b.daily[b.days >= BOUND].sum()) / 1000
        out[key] = {
            **report(b),
            "by_year_pp": {"2025": round(a, 6), "2026": round(z, 6)},
            "net_by_asset": {
                k: round(float(s.daily.sum()), 6) for k, s in zip(SYMBOLS, sub, strict=True)
            },
        }
    return out


def evaluate(cache):
    STUDY.check_design()
    panel = [load_chain(cache, a, True) for a in SYMBOLS]
    s = STUDY.signals(panel, STUDY.get_feeds(cache, True), LOCK_DATE)
    base = run_all(panel, s, NAMES)
    earlier = json.loads(STUDY.result_file.read_text(encoding="utf8"))
    total = 0
    for k, (b, sub) in base.items():
        if not all(earlier["cases"]["base"][k][v] == x for v, x in report(b).items()):
            raise ArithmeticError("Changed base report")
        for c, leg in zip(panel, sub, strict=True):
            total += reconstruct(c, leg, BASE)[0]
    tape = read_minutes(cache, requested(panel, base, NAMES))
    peak = verify_volume(panel, base, tape, NAMES)
    prior = json.loads(STUDY.checks_file.read_text(encoding="utf8"))
    executions = {}
    for key, case in CASES.items():
        run = {k: matches(panel, parts, tape, case) for k, (_, parts) in base.items()}
        if any(run[k] != prior["minute"][key][k] for k in NAMES if k != NAME):
            raise ArithmeticError("Minute result not reproduced")
        executions[key] = run
    samples = {}
    for key, cost in SCENARIOS.items():
        samples[key] = details(base if key == "base" else run_all(panel, s, (NAME, REFERENCE), cost))
    starts = []
    for day in s.days:
        dt = calendar(day)
        if dt.day != 1:
            continue
        b = run_all(panel, slice_days(s, dt, END), (NAME, REFERENCE))
        starts.append(
            dict(first=str(dt), days=len(b[NAME][0].days), gap_pp=gap(b[NAME][0], b[REFERENCE][0]))
        )
        if offset(dt) == BOUND:
            samples["restart"] = details(b)
    b = base[NAME][0]
    comps = {k: paired(b, v[0], s.days) for k, v in base.items() if k != NAME}
    return dict(
        exploratory=True,
        hourly_pairs=total,
        peak_share_pct=peak,
        minute=executions,
        starts=starts,
        cases=samples,
        comparisons=comps,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--cache", type=Path, default=ROOT / "local")
    cli.add_argument("--initial", action="store_true")
    a = cli.parse_args()
    summary = evaluate(a.cache)
    save(OUT, summary, a.initial)
    print(summary["comparisons"][REFERENCE])
    print(summary["minute"]["close_01"][NAME])


if __name__ == "__main__":
    main()
