"""Verify aggregate evidence with Python 3.12 alone. No network requests or input tapes."""

from __future__ import annotations

import argparse
import json
import math
from datetime import datetime
from pathlib import Path
from statistics import mean

from acquire import DAYS, HOLDOUT, KINDS, ROOT, VENUES, key, pinned

EVIDENCE = ROOT / "evidence"


def check(condition, note):
    if not condition:
        raise ValueError(note)


def equal(a, b, note):
    if not math.isclose(a, b, abs_tol=1e-9, rel_tol=1e-10):
        raise ValueError(f"{note}: {a} vs {b}")


def read(root, name):
    return json.loads((root / (name + ".json")).read_text(encoding="utf8"))


def coverage(rows, dates, pins):
    index = {(r["day"], r["venue"]): r for r in rows}
    check(len(rows) == len(index) == len(dates) * 2, "Duplicate or missing pair")
    for d in dates:
        for v in VENUES:
            r = index[d, v]
            for k in KINDS:
                check(pins[key(d, v, k)]["sha256"] == r[k]["sha256"], "Archive mismatch")
                check(r[k]["rows"] > r[k]["excluded"] >= 0, "Source counts")
            for m in r["match_audit"].values():
                check(
                    sum(m[k] for k in ("filled", "unfilled", "stale", "post_only_reject"))
                    == 2 * r["decisions"],
                    "Missing match outcome",
                )
                check(m["labelled"] <= m["filled"], "Missing fill")
    return index


def bins(rows, n, count, event_key):
    check([r["decile"] for r in rows] == list(range(1, 11)), "Bin sequence")
    check(sum(r["fills"] for r in rows) == n, "Bin denominators")
    check(sum(r[event_key] for r in rows) == count, "Bin numerators")
    for b in rows:
        equal(b["observed"], b[event_key] / b["fills"], "Observed rate")
        check(0 <= b["predicted"] <= 1, "Bin probability")
    check(all(a["predicted"] <= b["predicted"] for a, b in zip(rows, rows[1:])), "Bin order")


def ledger_check(row):
    check(row["requested"] == row["submitted"] + row["blocked"], "Order accounting")
    check(0 <= row["executions"] <= min(row["potential"], row["submitted"]), "Fill count")
    check(0 <= row["peak_lots"] <= 5, "Inventory limit")
    equal(row["maker_fee_usdt"], row["turnover_usdt"] / 1e4, "Fee calculation")
    net = (
        row["gross_usdt"]
        + row["funding_usdt"]
        - row["maker_fee_usdt"]
        - row["terminal_spread_usdt"]
        - row["terminal_fee_usdt"]
    )
    equal(row["net_usdt"], net, "Net P&L")
    if "net_at_maker_bp" in row:
        equal(net / row["turnover_usdt"] * 1e4, row["net_per_turnover_bp"], "Net per turnover")
        for fee, value in row["net_at_maker_bp"].items():
            equal(net + (1 - int(fee)) * row["maker_fee_usdt"], value, "Fee stress")


def verify_policy(rolled, rows):
    ledger_check(rolled)
    for name in (
        "requested",
        "labelled",
        "adverse",
        "executions",
        "blocked",
        "net_usdt",
        "gross_usdt",
        "turnover_usdt",
        "maker_fee_usdt",
        "funding_usdt",
    ):
        equal(rolled[name], sum(d[name] for d in rows), name)
    equal(rolled["bad_rate"], rolled["adverse"] / rolled["labelled"], "Adverse rate")
    equal(
        rolled["matched_rate"], sum(r["matched_expected"] for r in rows) / rolled["labelled"], "Control"
    )
    equal(rolled["retention"], rolled["requested"] / rolled["eligible"], "Retention")
    equal(
        rolled["at_limit_share"],
        sum(d["at_limit_ticks"] for d in rows) / sum(d["inventory_ticks"] for d in rows),
        "Cap time",
    )


def tail_report(data, dates, n):
    rows = data["venue_days"]
    check(
        [(d["day"], d["venue"]) for d in rows] == [(d, v) for d in dates for v in VENUES], "Tail dates"
    )
    check(data["target_bp"] == 5 and data["fills"] == n == sum(d["fills"] for d in rows), "Tail sample")
    check(sum(d["events"] for d in rows) == data["events"], "Tail events")
    bins(data["deciles"], n, data["events"], "events")
    for name, m in data["pooled"].items():
        equal(m["mean_venue_day_auc"], mean(r["metrics"][name]["auc"] for r in rows), "Tail macro AUC")
        equal(m["brier"], sum(r["metrics"][name]["brier"] * r["fills"] for r in rows) / n, "Tail Brier")
        if name in data.get("paired_auc_gain", {}):
            dist = data["paired_auc_gain"][name]
            equal(
                dist["mean"],
                data["pooled"]["full"]["mean_venue_day_auc"] - m["mean_venue_day_auc"],
                "Paired tail difference",
            )
            gain = [
                sum(
                    r["metrics"]["full"]["auc"] - r["metrics"][name]["auc"]
                    for r in rows
                    if r["day"] == d
                )
                for d in dates
            ]
            check(sum(g > 0 for g in gain) == dist["dates_better"], "Tail sign count")


def verify(root, *, bootstrap=False):
    out = read(root, "summary")
    daily, audits = read(root, "venue_days"), read(root, "coverage")
    idx = coverage(audits, DAYS, pinned())
    panel = out["panel"]
    for k in KINDS:
        check(sum(d[k]["rows"] for d in audits) == panel["raw_rows"][k], "Raw rows")
        check(sum(d[k]["excluded"] for d in audits) == panel["excluded"][k], "Excluded rows")
    test_days = DAYS[12:]
    check(len(daily) == 2 * len(test_days), "Primary date count")
    check(
        [(r["day"], r["venue"]) for r in daily] == [(d, v) for d in test_days for v in VENUES],
        "Day pairing",
    )
    check(len(out["folds"]) == 6, "Fold count")
    for i, fold in enumerate(out["folds"]):
        check(fold["train_last"] == DAYS[11 + i * 4], "Training boundary")
        check(tuple(fold["test"]) == test_days[4 * i : 4 * i + 4], "Test boundary")
        group = [r for r in daily if r["day"] in fold["test"]]
        check(all(r["fold"] == i + 1 for r in group), "Fold assignment")
        check(sum(r["eligible"] for r in group) == fold["scored"], "Fold predictions")
        for k, row in fold["policies"].items():
            verify_policy(row, [r["scenarios"]["base"][k] for r in group])
    for r in daily:
        source = idx[r["day"], r["venue"]]
        check(r["eligible"] == source["eligible"], "Eligible sides")
        for case, policies in r["scenarios"].items():
            check(
                policies["all"]["labelled"] == source["match_audit"][case]["labelled"], "Label coverage"
            )
            for policy in policies.values():
                ledger_check(policy)
    for case, group in out["scenarios"].items():
        for name, row in group.items():
            verify_policy(row, [d["scenarios"][case][name] for d in daily])
    for venue, group in out["by_venue"].items():
        for name, row in group.items():
            verify_policy(row, [d["scenarios"]["base"][name] for d in daily if d["venue"] == venue])
    n = panel["labelled"]
    check(
        sum(r["labels"] for r in daily) == n and sum(r["errors"] for r in daily) == panel["adverse"],
        "Primary counts",
    )
    check(sum(r["eligible"] for r in daily) == panel["scored"], "Quote predictions")
    check(
        panel["decision_disagreements"] == 0 and panel["max_abs_probability_error"] <= 1e-12,
        "Inference parity",
    )
    bins(out["deciles"], n, panel["adverse"], "adverse")
    for name, m in out["models"].items():
        equal(m["mean_venue_day_auc"], mean(d["tests"][name]["auc"] for d in daily), "Primary macro AUC")
        equal(
            m["brier"], sum(d["tests"][name]["brier"] * d["labels"] for d in daily) / n, "Primary Brier"
        )
    inf = out["inference"]
    policies = out["scenarios"]["base"]
    model = policies["full"]
    equal(
        100 * (model["matched_rate"] - model["bad_rate"]),
        inf["matched_reduction_pp"]["estimate"],
        "Matched lift",
    )
    equal(
        100 * (policies["all"]["bad_rate"] - model["bad_rate"]),
        inf["bad_rate_reduction_pp"]["estimate"],
        "Raw lift",
    )
    kept = [r["scenarios"]["base"]["full"] for r in daily]
    signs = [
        sum(p["matched_expected"] - p["adverse"] for p in kept[i : i + 2]) > 0
        for i in range(0, len(kept), 2)
    ]
    check(sum(signs) == inf["dates_beating_matched"], "Paired signs")
    if bootstrap:
        from evaluate import paired_intervals

        estimates = paired_intervals(daily)
        for key, stat in estimates.items():
            if isinstance(stat, dict):
                for field, value in stat.items():
                    equal(value, inf[key][field], "Bootstrap " + key)
            else:
                check(stat == inf[key], key)
    other = read(root, "risk")
    tail_report(other["exploratory"], test_days, n)
    extra = other["extra_date"]
    check(
        extra["day"] == HOLDOUT > max(test_days)
        and extra["train_last"] == out["folds"][-1]["train_last"],
        "Extra date",
    )
    coverage(extra["coverage"], (HOLDOUT,), pinned(holdout=True))
    for row in extra["policies"].values():
        ledger_check(row)
    tail_report(extra["tail"], (HOLDOUT,), extra["policies"]["all"]["labelled"])
    shadow = read(EVIDENCE, "shadow")
    duration = datetime.fromisoformat(shadow["last_utc"]) - datetime.fromisoformat(shadow["first_utc"])
    check(duration.total_seconds() + 1 == shadow["scheduled_ticks"], "Observation span")
    check(
        shadow["scheduled_ticks"] == shadow["on_time_ticks"] + sum(shadow["suppressed"].values()),
        "Observation totals",
    )
    check(
        shadow["on_time_ticks"] <= shadow["scored_ticks"] <= shadow["scheduled_ticks"],
        "Observation scores",
    )
    print(f"Verified {len(daily)} held-out venue-days, {n:,} labelled fills and one separate date.")
    print(
        f"Matched difference {inf['matched_reduction_pp']['estimate']:.3f} pp across {sum(signs)}/{len(signs)} positive dates."
    )
    print(
        f"Tail ROC AUC {other['exploratory']['pooled']['full']['auc']:.4f}, extra date {extra['tail']['pooled']['full']['auc']:.4f}."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cache", type=Path, default=EVIDENCE, help="Directory of historical aggregates to check"
    )
    parser.add_argument(
        "--bootstrap",
        action="store_true",
        help="Recompute paired intervals using the pinned environment",
    )
    options = parser.parse_args()
    verify(options.cache, bootstrap=options.bootstrap)
    if options.cache == EVIDENCE:
        from check_results import main as check_extensions
        from verify_hedges import main as check_hedges
        from verify_positioning import checks as check_positioning
        from verify_switches import main as check_switches

        check_extensions()
        check_hedges()
        check_switches()
        check_positioning()
