"""Exploratory tail-risk scores, followed by one independent paired-date check."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from threadpoolctl import threadpool_limits

from acquire import HOLDOUT, ROOT, VENUES, pinned
from evaluate import BOOTSTRAPS, SEED, evaluate_day, metric, policy_totals
from features import side_features
from panel import build_pair, check_panel, stem
from walk import PARAMS, columns, file_path, fit, folds, scores, training_rows

TAIL_BP = 5
GROUPS = ("volatility", "local", "full")


def tail_columns(names):
    all_names = names + ["side"]
    return {
        **{k: v for k, v in columns(names).items() if k in GROUPS},
        "volatility": [all_names.index(k) for k in ("rv30", "venue", "side")],
    }


def fit_tail(root, train):
    x, y, names = training_rows(root, train, adverse_bp=TAIL_BP)
    if not y.any() or y.all():
        raise ValueError("No tail variation")
    indices = tail_columns(names)
    models = {k: HistGradientBoostingClassifier(**PARAMS).fit(x[:, indices[k]], y) for k in GROUPS}
    return models, names, indices


def forecast(root, day, venue, frozen):
    """Only already-labelled fills are needed for the predictive severity check."""
    models, names, indices = frozen
    with np.load(file_path(root, day, venue), allow_pickle=False) as p:
        if p["names"].tolist() != names:
            raise ValueError("Feature set has changed")
        marks = p["marks"][:, 0, :].ravel()
        rows = np.flatnonzero(np.isfinite(marks))
        x = side_features(p["x"], names, rows)
    y = marks[rows] <= -TAIL_BP
    pred = {k: models[k].predict_proba(x[:, indices[k]])[:, 1] for k in GROUPS}
    summary = dict(
        day=day,
        venue=venue,
        fills=len(rows),
        events=int(y.sum()),
        metrics={k: metric(y, p) for k, p in pred.items()},
    )
    return summary, dict(y=y, **pred)


def describe(pairs):
    rows, arrays = zip(*pairs)
    data = {k: np.concatenate([p[k] for p in arrays]) for k in ("y", *GROUPS)}
    y = data["y"]
    overall = {}
    for name in GROUPS:
        values = [d["metrics"][name]["auc"] for d in rows]
        overall[name] = {**metric(y, data[name]), "mean_venue_day_auc": float(np.mean(values))}
    ranking = []
    for group, ix in enumerate(np.array_split(np.argsort(data["full"], kind="stable"), 10), 1):
        ranking.append(
            dict(
                decile=group,
                fills=len(ix),
                events=int(y[ix].sum()),
                predicted=float(data["full"][ix].mean()),
                observed=float(y[ix].mean()),
            )
        )
    result = dict(
        target_bp=TAIL_BP,
        fills=len(y),
        events=int(y.sum()),
        pooled=overall,
        venue_days=rows,
        deciles=ranking,
    )
    if len(rows) == 2:
        return result
    dates = sorted({r["day"] for r in rows})
    draws = np.random.default_rng(SEED).integers(len(dates), size=(BOOTSTRAPS, len(dates)))
    result["paired_auc_gain"] = {}
    for ref in ("volatility", "local"):
        gain = np.array(
            [
                np.mean(
                    [
                        r["metrics"]["full"]["auc"] - r["metrics"][ref]["auc"]
                        for r in rows
                        if r["day"] == d
                    ]
                )
                for d in dates
            ]
        )
        lo, hi = np.quantile(gain[draws].mean(axis=1), [0.025, 0.975])
        result["paired_auc_gain"][ref] = dict(
            mean=float(gain.mean()), lo=float(lo), hi=float(hi), dates_better=int((gain > 0).sum())
        )
    return result


def independent_check(root, last_fit, last_train, last_i):
    """Use the primary release binary and its unchanged thresholds on the new date."""
    pins = pinned(holdout=True)
    if HOLDOUT <= max(list(folds())[-1][1]):
        raise ValueError("Invalid independent input set")
    build_pair(root, HOLDOUT, pins)
    folder = root / "scores"
    metadata = json.loads((folder / f"fold-{last_i}.json").read_text(encoding="utf8"))
    if metadata["train_last"] != max(last_train):
        raise ValueError("Inconsistent training window")
    x, y, names = training_rows(root, last_train)
    cols = columns(names)
    models = fit(x, y, cols)
    del x, y
    final, private, coverage = [], [], []
    for venue in VENUES:
        rows, pred, _ = scores(root, HOLDOUT, venue, names, models, cols, folder / f"model-{last_i}.bin")
        pred["full"] = pred.pop("rust")
        np.savez(folder / f"{HOLDOUT}-{venue}.npz", rows=rows, **pred)
        record, forecasts = evaluate_day(root, HOLDOUT, venue, metadata)
        final.append(record)
        private.append(forecasts)
        coverage.append(
            json.loads(stem(root, HOLDOUT, venue).with_suffix(".json").read_text(encoding="utf8"))
        )
    labels = np.concatenate([p["y"] for p in private])
    return dict(
        day=HOLDOUT,
        train_last=max(last_train),
        coverage=coverage,
        primary={name: metric(labels, np.concatenate([p[name] for p in private])) for name in models},
        policies={name: policy_totals(final, "base", name) for name in ("all", "linear", "full")},
        tail=describe([forecast(root, HOLDOUT, v, last_fit) for v in VENUES]),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "local")
    parser.add_argument("--threads", type=int, default=4, choices=range(1, 17))
    args = parser.parse_args()
    root = args.cache
    check_panel(root)
    output = []
    with (
        threadpool_limits(limits=1, user_api="blas"),
        threadpool_limits(limits=args.threads, user_api="openmp"),
    ):
        for i, (train, test) in enumerate(folds()):
            frozen = fit_tail(root, train)
            output.extend(forecast(root, day, v, frozen) for day in test for v in VENUES)
            print(f"Tail fold {i + 1} through {test[-1]}", flush=True)
        result = dict(exploratory=describe(output), extra_date=independent_check(root, frozen, train, i))
    (root / "risk.json").write_text(
        json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf8"
    )
    print(json.dumps(result["exploratory"]["pooled"], indent=2))


if __name__ == "__main__":
    main()
