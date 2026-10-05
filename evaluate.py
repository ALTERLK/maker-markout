"""Aggregate the paired walk-forward study. Sensitive inputs and predictions stay local."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.metrics import average_precision_score, roc_auc_score

from acquire import DAYS, KINDS, ROOT, VENUES
from features import DECISION_SECONDS
from ledger import ADVERSE_BP, MAKER_BP, classification_counts, ledger
from panel import CASES, check_panel
from walk import MODELS, WARMUP, file_path, folds

BOOTSTRAPS = 5_000
SEED = 919
POLICIES = ("all", "linear", "full")
BUCKET = DECISION_SECONDS // 3_600


def metric(y, p):
    y = np.asarray(y, dtype=np.int8)
    if len(y) < 2 or y.min() == y.max():
        raise ValueError("Insufficient label variation")
    return dict(
        auc=float(roc_auc_score(y, p)),
        brier=float(np.mean(np.square(y - p))),
        ap=float(average_precision_score(y, p)),
    )


def evaluate_day(root, day, venue, fold):
    """Return only date-level aggregate counters and a private prediction frame."""
    with np.load(file_path(root, day, venue), allow_pickle=False) as panel:
        limit, fills, marks, mid, close, funding = (
            panel[k] for k in ("limit", "fills", "marks", "mid", "close", "funding")
        )
    eligible = limit > 0
    with np.load(root / "scores" / f"{day}-{venue}.npz", allow_pickle=False) as pred:
        rows = pred["rows"]
        if not np.array_equal(np.flatnonzero(eligible), rows):
            raise ValueError("Scores do not cover the full eligible decision grid")
        score = {model: pred[model] for model in MODELS}
    selection = {"all": eligible}
    for name in ("linear", "full"):
        sel = np.zeros_like(eligible)
        sel.ravel()[rows] = score[name] <= fold["thresholds"][venue][name]
        selection[name] = sel
    base = marks[:, 0, :].ravel()[rows]
    ok = np.isfinite(base)
    labels = base[ok] <= -ADVERSE_BP
    predictions = {k: s[ok] for k, s in score.items()}
    stats = {k: metric(labels, p) for k, p in predictions.items()}
    rec = dict(
        day=day,
        venue=venue,
        fold=int(fold["fold"]),
        eligible=int(eligible.sum()),
        errors=int(labels.sum()),
        labels=int(ok.sum()),
        tests=stats,
        scenarios={},
    )
    for k, case in enumerate(CASES):
        data = {}
        for strategy, mask in selection.items():
            if strategy == "linear" and case != "base":
                continue
            possible = fills[:, k] > 0
            candidate = classification_counts(marks[:, k], mask, BUCKET)
            accounting, actual = ledger(limit, possible, mask, mid, close, funding)
            data[strategy] = {
                **candidate,
                **accounting,
                "potential": int((mask & possible).sum()),
                "executed_labelled": int((actual & np.isfinite(marks[:, k])).sum()),
                "executed_adverse": int((actual & (marks[:, k] <= -ADVERSE_BP)).sum()),
            }
        rec["scenarios"][case] = data
    if rec["scenarios"]["base"]["all"]["labelled"] != len(labels):
        raise ValueError("Eligibility mismatch")
    return rec, {"y": labels, **predictions}


def policy_totals(records, scenario, name):
    rows = [r["scenarios"][scenario][name] for r in records]

    def total(k):
        return sum(row[k] for row in rows)

    volume = total("turnover_usdt")
    net = total("net_usdt")
    return {
        "eligible": sum(r["eligible"] for r in records),
        "requested": total("requested"),
        "submitted": total("submitted"),
        "blocked": total("blocked"),
        "potential": total("potential"),
        "labelled": total("labelled"),
        "adverse": total("adverse"),
        "retention": total("requested") / sum(r["eligible"] for r in records),
        "bad_rate": total("adverse") / total("labelled"),
        "matched_rate": total("matched_expected") / total("labelled"),
        "markout_bp": total("markout_sum_bp") / total("labelled"),
        "executions": total("executions"),
        "executed_bad_rate": total("executed_adverse") / total("executed_labelled"),
        "turnover_usdt": volume,
        "gross_usdt": total("gross_usdt"),
        "maker_fee_usdt": total("maker_fee_usdt"),
        "terminal_spread_usdt": total("terminal_spread_usdt"),
        "terminal_fee_usdt": total("terminal_fee_usdt"),
        "funding_usdt": total("funding_usdt"),
        "net_usdt": net,
        "net_per_turnover_bp": net / volume * 1e4,
        "net_at_maker_bp": {str(f): net + (MAKER_BP - f) * volume / 1e4 for f in (0, 1, 2)},
        "breakeven_maker_bp": MAKER_BP + net / volume * 1e4,
        "worst_venue_day_dd_usdt": max(r["max_drawdown_usdt"] for r in rows),
        "peak_lots": max(r["peak_lots"] for r in rows),
        "mean_abs_lots": total("inventory_abs_sum") / total("inventory_ticks"),
        "at_limit_share": total("at_limit_ticks") / total("inventory_ticks"),
    }


def paired_intervals(records):
    """Resample dates jointly. Recompute each ratio of sums within each draw."""
    days = sorted({r["day"] for r in records})
    if not days or any(
        sorted(r["venue"] for r in records if r["day"] == d) != sorted(VENUES) for d in days
    ):
        raise ValueError("Incomplete venue pair")
    sample = np.random.default_rng(SEED).integers(len(days), size=(BOOTSTRAPS, len(days)))

    def per_day(strategy, key):
        return np.array(
            [sum(r["scenarios"]["base"][strategy][key] for r in records if r["day"] == d) for d in days],
            dtype=np.float64,
        )

    def estimate(a, b):
        return a.sum() / b.sum(), a[sample].sum(axis=1) / b[sample].sum(axis=1)

    def interval(value, draws):
        lo, hi = np.quantile(draws, [0.025, 0.975])
        return dict(estimate=float(value), lo=float(lo), hi=float(hi))

    kept = per_day("full", "labelled")
    bad = per_day("full", "adverse")
    expected = per_day("full", "matched_expected")
    all_rate, all_draws = estimate(per_day("all", "adverse"), per_day("all", "labelled"))
    filtered, filtered_draws = estimate(bad, kept)
    matched, matched_draws = estimate(expected, kept)
    result = {
        "dates": len(days),
        "resamples": BOOTSTRAPS,
        "seed": SEED,
        "bad_rate_reduction_pp": interval(
            100 * (all_rate - filtered), 100 * (all_draws - filtered_draws)
        ),
        "matched_reduction_pp": interval(
            100 * (matched - filtered), 100 * (matched_draws - filtered_draws)
        ),
        "dates_beating_matched": int((bad < expected).sum()),
        "dates_beating_passive": int(
            np.sum(bad / kept < per_day("all", "adverse") / per_day("all", "labelled"))
        ),
    }
    for model in ("linear", "local"):
        deltas = np.array(
            [
                np.mean(
                    [
                        r["tests"]["full"]["auc"] - r["tests"][model]["auc"]
                        for r in records
                        if r["day"] == d
                    ]
                )
                for d in days
            ]
        )
        result[f"mean_venue_day_auc_gain_vs_{model}"] = interval(
            deltas.mean(), deltas[sample].mean(axis=1)
        )
    return result


def analysis(root, audits):
    records, forecasts, info = [], [], []
    for i, (training, test) in enumerate(folds()):
        f = json.loads((root / "scores" / f"fold-{i}.json").read_text(encoding="utf8"))
        if tuple(f["test"]) != test or f["train_last"] != training[-1] or f["train_last"] >= min(test):
            raise ValueError("Training and test periods overlap")
        info.append(f)
        for d in test:
            for v in VENUES:
                r, p = evaluate_day(root, d, v, f)
                records.append(r)
                forecasts.append(p)
        print(f"Evaluated fold {i + 1}", flush=True)
    y = np.concatenate([f["y"] for f in forecasts])
    results = {}
    for name in MODELS:
        scores = np.concatenate([f[name] for f in forecasts])
        values = [r["tests"][name]["auc"] for r in records]
        results[name] = {
            **metric(y, scores),
            "mean_venue_day_auc": float(np.mean(values)),
            "median_venue_day_auc": float(np.median(values)),
            "by_venue": {},
        }
        for v in VENUES:
            pr = [e for r, e in zip(records, forecasts) if r["venue"] == v]
            results[name]["by_venue"][v] = metric(
                np.concatenate([a["y"] for a in pr]), np.concatenate([a[name] for a in pr])
            )
    deciles = []
    scores = np.concatenate([f["full"] for f in forecasts])
    order = np.argsort(scores, kind="stable")
    for j, ix in enumerate(np.array_split(order, 10), start=1):
        deciles.append(
            dict(
                decile=j,
                fills=len(ix),
                predicted=float(scores[ix].mean()),
                observed=float(y[ix].mean()),
                adverse=int(y[ix].sum()),
            )
        )
    report = {
        "panel": {
            "first": DAYS[0],
            "last": DAYS[-1],
            "venues": list(VENUES),
            "dates": len(DAYS),
            "venue_days": len(audits),
            "test_dates": len(DAYS) - WARMUP,
            "files": len(audits) * len(KINDS),
            "raw_rows": {name: sum(a[name]["rows"] for a in audits) for name in KINDS},
            "excluded": {name: sum(a[name]["excluded"] for a in audits) for name in KINDS},
            "funding_windows": sum(a["funding_windows"] for a in audits),
            "missing_funding_windows": sum(a["missing_funding_windows"] for a in audits),
            "stale_equity_marks": sum(a["stale_equity_marks"] for a in audits),
            "scored": sum(f["scored"] for f in info),
            "labelled": len(y),
            "adverse": int(y.sum()),
            "max_abs_probability_error": max(f["max_abs_error"] for f in info),
            "decision_disagreements": sum(f["decision_disagreements"] for f in info),
        },
        "models": results,
        "deciles": deciles,
        "inference": paired_intervals(records),
        "scenarios": {
            s: {m: policy_totals(records, s, m) for m in POLICIES if m != "linear" or s == "base"}
            for s in CASES
        },
        "by_venue": {
            v: {m: policy_totals([r for r in records if r["venue"] == v], "base", m) for m in POLICIES}
            for v in VENUES
        },
        "folds": [],
    }
    for f in info:
        subset = [r for r in records if r["fold"] == f["fold"]]
        grouped = [p for r, p in zip(records, forecasts) if r["fold"] == f["fold"]]
        yy = np.concatenate([g["y"] for g in grouped])
        report["folds"].append(
            {
                **{k: f[k] for k in ("fold", "train_last", "test", "fit_labels", "scored")},
                "auc": {n: metric(yy, np.concatenate([g[n] for g in grouped]))["auc"] for n in MODELS},
                "policies": {m: policy_totals(subset, "base", m) for m in POLICIES},
            }
        )
    return report, records


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    args = p.parse_args()
    audits = check_panel(args.cache)
    report, daily = analysis(args.cache, audits)
    for name, record in (("summary", report), ("venue_days", daily), ("coverage", audits)):
        (args.cache / f"{name}.json").write_text(
            json.dumps(record, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf8"
        )
    print(json.dumps(report["panel"], indent=2))


if __name__ == "__main__":
    main()
