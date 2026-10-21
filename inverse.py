"""Score the full development grid or evaluate the selected inverse hedge policy."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from acquire import ROOT, sha
from archives import LOCK_DATE
from carry import block_interval
from carry_data import VALID
from delivery_design import save
from delivery_evaluate import pct
from inverse_book import BASE, STRESS, Incomplete, Scenario, describe, simulate
from inverse_model import BOOKS, LEARNED, SIGNALS, predict
from inverse_panel import ASSETS, clock, index, load_all

LOCK = ROOT / "evidence" / "inverse_design.json"
RESULT = ROOT / "evidence" / "inverse.json"
POLICIES = ("discount", "protect", "protection_only", "reserve")
GRID = (*BOOKS, *(p + "/" + m for p in POLICIES for m in SIGNALS))
LEARNERS = tuple(k for k in GRID if k.split("/")[-1] in LEARNED)
PASSIVE = "perpetual"
CASES = {"base": BASE, "joint": STRESS, "thin": Scenario(cap=0.01), "delay": Scenario(lag=2)}


def score(rows):
    # Equivalent to averaging normal and adverse P&L, then deducting the
    # largest marked decline and half the best asset's positive contribution.
    table = {}
    for name in LEARNERS:
        a = rows[name]["base"]
        z = rows[name]["joint"]
        best = max(0.0, max(a["by_asset_excess"].values()))
        table[name] = round((a["net"] + z["net"]) * 0.5 - 1000 * a["mark_dd_pct"] - 0.5 * best, 6)
    return max(table, key=table.get), table


def review(books, days, assets=ASSETS):
    base, passive = books[PASSIVE]
    out = {}
    for key, (b, sub) in books.items():
        delta = b.pnl - base.pnl
        by_asset = {
            s: round(float((a.pnl - r.pnl).sum()), 6)
            for s, a, r in zip(assets, sub, passive, strict=True)
        }
        years = sorted({clock(t).year for t in days})
        by_year = {
            str(y): pct(sum(x for t, x in zip(days, delta, strict=True) if clock(t).year == y))
            for y in years
        }
        out[key] = dict(
            **describe(b),
            excess_pp=pct(delta.sum()),
            by_asset_excess=by_asset,
            by_year_pp=by_year,
            ex_best_asset_pp=pct(delta.sum() - max(by_asset.values())),
        )
    return out


def design(panel):
    if any(c.n != index(LOCK_DATE) for c in panel):
        raise ValueError("The evaluation period cannot enter the design")
    f = predict(panel, VALID)
    table = {key: {} for key in GRID}
    for label, cost in (("base", BASE), ("joint", STRESS)):
        books = {key: simulate(panel, f, key, cost) for key in GRID}
        for key, record in review(books, f.days).items():
            table[key][label] = record
    selected, rank = score(table)
    return dict(
        first=str(VALID),
        last=str(clock(f.days[-1])),
        days=len(f.days),
        selected=selected,
        rank=rank,
        comparison=table,
        errors=f.errors,
        windows=f.audit,
        coverage={p.asset: p.audit for p in panel},
    )


def fixed():
    spec = json.loads(LOCK.read_text(encoding="utf8"))
    selected, rank = score(spec["comparison"])
    if spec["selected"] != selected or spec["rank"] != rank:
        raise ValueError("Inconsistent development record")
    return selected


def comparators(selected):
    policy = selected.rsplit("/", 1)[0] + "/" if "/" in selected else ""
    return list(dict.fromkeys([selected, *BOOKS, *(policy + k for k in SIGNALS)]))


def evaluate(panel):
    key = fixed()
    f = predict(panel, LOCK_DATE)
    base = {m: simulate(panel, f, m) for m in comparators(key)}
    policy = base[key][0]
    cases = {}
    for title, friction in CASES.items():
        if friction == BASE:
            rows = base
        else:
            try:
                rows = {m: simulate(panel, f, m, friction) for m in (key, PASSIVE)}
            except Incomplete as exc:
                if title != "thin":
                    raise
                cases[title] = {"incomplete": str(exc)}
                continue
        cases[title] = review(rows, f.days)
    stats = cases["base"]
    details = {s: {m: describe(base[m][1][i]) for m in (key, PASSIVE)} for i, s in enumerate(ASSETS)}
    samples = {}
    for m, (other, _) in base.items():
        if m == key:
            continue
        gap = policy.pnl - other.pnl
        samples[m] = {str(k): block_interval(gap, length=k) for k in (28, 56, 91)}
    store = {}
    for i, t in enumerate(f.days):
        store.setdefault(str(clock(t))[:7], []).append(i)
    monthly = []
    for month, ix in store.items():
        sums = {m: round(float(v[0].pnl[ix].sum()), 6) for m, v in base.items()}
        monthly.append(dict(month=month, days=len(ix), pnl=sums))
    excess = stats[key]["excess_pp"]
    return dict(
        first=str(LOCK_DATE),
        last=str(clock(f.days[-1])),
        days=len(f.days),
        selected=key,
        design_sha=sha(LOCK),
        clears_threshold=excess >= 0.5 and cases["joint"][key]["excess_pp"] > 0,
        cases=cases,
        sleeves=details,
        paired_bands_pp=samples,
        monthly=monthly,
        errors=f.errors,
        coverage={p.asset: p.audit for p in panel},
        windows=f.audit,
    )


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("task", choices=("design", "evaluate"))
    cli.add_argument("--cache", type=Path, default=ROOT / "local")
    cli.add_argument("--initial", action="store_true")
    args = cli.parse_args()
    if args.task == "design":
        result = design(load_all(args.cache))
        print(result["selected"], result["rank"])
        path = LOCK
    else:
        fixed()
        result = evaluate(load_all(args.cache, True))
        print(
            result["selected"], result["cases"]["base"][result["selected"]], result["clears_threshold"]
        )
        path = RESULT
    save(path, result, args.initial)


if __name__ == "__main__":
    main()
