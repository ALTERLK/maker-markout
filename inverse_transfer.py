"""Compare always-invested controls, then transfer with zero target labels in training."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from acquire import ROOT
from archives import LOCK_DATE
from carry import block_interval
from delivery_design import save
from inverse import CASES, PASSIVE, RESULT, fixed, review
from inverse_archives import ASSETS, TARGETS
from inverse_book import Incomplete, simulate
from inverse_model import BOOKS, predict
from inverse_panel import clock, load, load_all

SOURCE_AUDIT = ROOT / "evidence" / "inverse_controls.json"
TEST_REPORT = ROOT / "evidence" / "inverse_transfer.json"
REFERENCE = "unanchored"


def compare(panel, f, transfer):
    labels = TARGETS if transfer else ASSETS
    choices = (*BOOKS, fixed())
    cases = {}
    bands = {}
    for title, cost in CASES.items():
        computed = {}
        incomplete = {}
        for tag in choices:
            try:
                computed[tag] = simulate(panel, f, tag, cost)
            except Incomplete as exc:
                incomplete[tag] = str(exc)
        if PASSIVE not in computed:
            raise ValueError("No complete passive reference")
        summary = review(computed, f.days, labels)
        cases[title] = dict(complete=summary, incomplete=incomplete)
        if title != "base":
            continue
        if not transfer:
            original = json.loads(RESULT.read_text(encoding="utf8"))
            for k, row in summary.items():
                if row != original["cases"]["base"][k]:
                    raise ArithmeticError(f"Non-reproduction for {k}")
        months = {}
        for j, d in enumerate(f.days):
            months.setdefault(str(clock(d))[:7], []).append(j)
        monthly = [
            dict(
                month=k,
                days=len(ix),
                pnl={m: round(float(v[0].pnl[ix].sum()), 6) for m, v in computed.items()},
            )
            for k, ix in months.items()
        ]
        for tag in ("unanchored", "anchored"):
            if tag not in computed:
                continue
            bands[tag] = {}
            for control in (PASSIVE, "longest", "trailing28", fixed()):
                if control in computed:
                    delta = computed[tag][0].pnl - computed[control][0].pnl
                    bands[tag][control] = {str(n): block_interval(delta, length=n) for n in (28, 56, 91)}
    return dict(
        first=str(LOCK_DATE),
        last=str(clock(f.days[-1])),
        days=len(f.days),
        reference=REFERENCE,
        cases=cases,
        monthly=monthly,
        paired_bands_pp=bands,
        errors=f.errors,
        windows=f.audit,
        coverage={c.asset: c.audit for c in panel},
        training_assets=list(ASSETS),
        scored_assets=list(labels),
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", type=Path, default=ROOT / "local")
    ap.add_argument("--initial", action="store_true")
    ap.add_argument("task", choices=("controls", "transfer"))
    args = ap.parse_args()
    source = load_all(args.cache, True)
    testing = args.task == "transfer"
    targets = [load(args.cache, s, True) for s in TARGETS] if testing else None
    prediction = predict(source, LOCK_DATE, targets)
    # No target rows enter standardisation or regression, even after they mature.
    original = json.loads(RESULT.read_text(encoding="utf8"))["windows"]
    for here, there in zip(prediction.audit, original, strict=True):
        for tag in ("fund", "term"):
            for field in ("train_n", "latest_label"):
                if here[tag][field] != there[tag][field]:
                    raise ArithmeticError("Fit changed in transfer")
    result = compare(targets if testing else source, prediction, testing)
    for k, v in result["cases"].items():
        print(k, {m: z["return_pct"] for m, z in v["complete"].items()}, v["incomplete"])
    save(TEST_REPORT if testing else SOURCE_AUDIT, result, args.initial)


if __name__ == "__main__":
    main()
