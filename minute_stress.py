"""Post-selection sensitivity to reference prices and one minute of unhedged exposure."""

from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

import numpy as np

from acquire import ROOT, sha
from archives import (
    FEED_PATHS,
    LOCK_DATE,
    MINUTE,
    START,
    SYMBOLS,
    input_path,
    manifest,
    records,
)
from carry import LOCK, RESULT
from carry_book import BOOK, Costs, execution
from carry_data import load, utc_ms
from carry_model import forecasts
from reconcile import reconstruct

METRICS = ROOT / "evidence" / "minute_stress.json"
SLICING = ROOT / "evidence" / "slicing.json"
START_MS = (START - date(1970, 1, 1)).days * 86400000
VARIANTS = ("hour_open", "vwap", "late_spot", "late_perp", "worst_print")


def needed_minutes(root, indices):
    """Retain the first five minutes at each scheduled order in memory."""
    panel = {}
    for name, pin in sorted(manifest(MINUTE).items()):
        path = input_path(root, name)
        if path.stat().st_size != pin["bytes"] or sha(path) != pin["sha256"]:
            raise ValueError(f"Minute source changed {name}")
        sym = next(s for s in SYMBOLS if f"/{s}/" in name)
        leg = "spot" if name.startswith(FEED_PATHS["spot"] + "/") else "perp"
        wanted = indices[sym]
        for r in records(path):
            ms = utc_ms(r[0])
            hour, rem = divmod(ms - START_MS, 3600000)
            if hour not in wanted or rem >= 300000 or rem % 60000:
                continue
            k = (sym, leg, hour, rem // 60000)
            if k in panel or utc_ms(r[6]) != ms + 59999:
                raise ValueError("Duplicate minute or interval mismatch")
            op, high, low = map(float, r[1:4])
            size = float(r[5])
            avg = float(r[7]) / size if size else 0.0
            if not (size > 0 and 0 < low - 1e-6 <= avg <= high + 1e-6 and low <= op <= high):
                raise ValueError("Invalid execution minute")
            panel[k] = (op, avg, low, high, size)
    if len(panel) != sum(len(v) for v in indices.values()) * 10:
        raise ValueError("Incomplete execution minutes")
    return panel


def reference(panel, sym, i, side, leg, kind, minute=0):
    delay = minute + int(kind == "late_" + leg)
    op, vwap, low, high, volume = panel[(sym, leg, i, delay)]
    if kind == "hour_open":
        return op, volume
    if kind == "worst_print":
        return (high if side > 0 else low), volume
    return vwap, volume


def children(schedule, slices):
    for hour, amount in schedule:
        if slices == 1:
            yield hour, 0, amount
            continue
        lots = round(abs(amount) * 1000)
        if abs(lots * 0.001 - abs(amount)) > 1e-9:
            raise ValueError("Not on quantity grid")
        whole, remainder = divmod(lots, slices)
        for j in range(slices):
            q = whole + int(j < remainder)
            if q:
                yield hour, j, np.copysign(q / 1000.0, amount)


def reprice(orders, panel, funding, kind, slices=1):
    if kind not in VARIANTS:
        raise ValueError("Unknown scenario")
    fees = slip = basis = 0.0
    fractions = {"spot": [], "perp": []}
    for sym, schedule in orders.items():
        if abs(sum(t[1] for t in schedule)) > 1e-9:
            raise ValueError("Unbalanced hedge")
        for i, minute, q in children(schedule, slices):
            spot, v1 = reference(panel, sym, i, q, "spot", kind, minute)
            perp, v2 = reference(panel, sym, i, -q, "perp", kind, minute)
            fractions["spot"].append(100 * abs(q) / v1)
            fractions["perp"].append(100 * abs(q) / v2)
            a, b, _ = execution(q, spot, perp, Costs())
            fees += a
            slip += b
            basis += q * (perp - spot)
    net = funding + basis - fees - slip
    return dict(
        pairs=len(fractions["spot"]),
        funding=funding,
        basis=round(float(basis), 6),
        fees=round(float(fees), 6),
        slip=round(float(slip), 6),
        net=round(float(net), 6),
        return_pct=round(float(net * 100 / BOOK), 6),
        volume_share_pct={
            k: {
                name: round(float(np.quantile(v, p)), 5)
                for name, p in (("median", 0.5), ("p95", 0.95), ("max", 1.0))
            }
            for k, v in fractions.items()
        },
    )


def analyse(root):
    spec = json.loads(LOCK.read_text(encoding="utf8"))["selected"]
    results = json.loads(RESULT.read_text(encoding="utf8"))
    benchmarks = {"ml": results["aggregate"], "always": results["controls"]["always"]}
    panel = [load(root, s, evaluation=True) for s in SYMBOLS]
    gate = (spec["entry"], spec["exit"])
    days, scores, _, _ = forecasts(panel, LOCK_DATE, (spec["model"],))
    events = {key: {s: [] for s in SYMBOLS} for key in benchmarks}
    indices = {k: set() for k in SYMBOLS}
    for key, model in (("ml", spec["model"]), ("always", "always")):
        for d, signal in zip(panel, scores[model], strict=True):
            trade = events[key][d.symbol]
            reconstruct(d, days, signal, gate, Costs(), orders=trade)
            indices[d.symbol].update(t for t, _ in trade)
    minutes = needed_minutes(root, indices)
    report = {}
    sliced = {}
    for key, orders in events.items():
        ref = benchmarks[key]
        report[key] = {k: reprice(orders, minutes, ref["funding"], k) for k in VARIANTS}
        sliced[key] = {
            k: reprice(orders, minutes, ref["funding"], k, 5) for k in ("vwap", "worst_print")
        }
        if report[key]["hour_open"]["pairs"] != ref["opens"] + ref["closes"] + ref["resizes"]:
            raise ValueError("Rebalance counts changed")
        for f in ("fees", "slip", "basis", "net"):
            np.testing.assert_allclose(report[key]["hour_open"][f], ref[f], atol=2e-6, rtol=0)
    return report, sliced


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--initial", action="store_true", help="Create the original pricing audit")
    args = p.parse_args()
    report, sliced = analyse(args.cache)
    text = json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.initial and not METRICS.exists():
        with METRICS.open("x", encoding="utf8", newline="\n") as f:
            f.write(text)
    elif text != METRICS.read_text(encoding="utf8"):
        raise ValueError("Minute sensitivity changed")
    for key, group in report.items():
        print(key, {s: r["net"] for s, r in group.items()}, group["vwap"]["volume_share_pct"])
    text = json.dumps(sliced, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.initial:
        with SLICING.open("x", encoding="utf8", newline="\n") as f:
            f.write(text)
    elif text != SLICING.read_text(encoding="utf8"):
        raise ValueError("Sliced execution sensitivity changed")
    for key, group in sliced.items():
        print(
            "5 minutes", key, {s: r["net"] for s, r in group.items()}, group["vwap"]["volume_share_pct"]
        )


if __name__ == "__main__":
    main()
