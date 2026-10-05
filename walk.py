"""Expanding, paired-date evaluation with independent Rust inference checks."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from acquire import DAYS, ROOT, VENUES
from bridge import export_trees, rust_score
from features import SIMPLE, side_features
from ledger import ADVERSE_BP
from panel import check_panel, stem

WARMUP = 12
STEP = 4
KEEP = 0.80
MODELS = ("linear", "local", "full")
SEED = 711
PARAMS = dict(
    max_iter=80,
    learning_rate=0.08,
    max_leaf_nodes=15,
    min_samples_leaf=200,
    max_bins=127,
    l2_regularization=10.0,
    early_stopping=False,
    random_state=SEED,
)


def folds():
    for k in range(WARMUP, len(DAYS), STEP):
        yield DAYS[:k], DAYS[k : k + STEP]


def file_path(root, day, v):
    return stem(root, day, v).with_suffix(".npz")


def training_rows(root, train, adverse_bp=ADVERSE_BP):
    samples, labels, names = [], [], None
    for day in train:
        for v in VENUES:
            with np.load(file_path(root, day, v), allow_pickle=False) as panel:
                n = panel["names"].tolist()
                if names is not None and n != names:
                    raise ValueError("Feature schema drift")
                names = n
                marks = panel["marks"][:, 0, :].ravel()
                rows = np.flatnonzero(np.isfinite(marks))
                samples.append(side_features(panel["x"], names, rows))
                labels.append(marks[rows] <= -adverse_bp)
    return np.vstack(samples), np.concatenate(labels).astype(np.int8), names


def columns(names):
    all_names = names + ["side"]
    return {
        "linear": [all_names.index(k) for k in SIMPLE],
        "local": [
            i for i, name in enumerate(all_names) if not name.startswith("peer_") and name != "gap"
        ],
        "full": slice(None),
    }


def fit(x, y, cols):
    models = {
        "linear": make_pipeline(StandardScaler(), LogisticRegression(max_iter=300, C=1)),
        "local": HistGradientBoostingClassifier(**PARAMS),
        "full": HistGradientBoostingClassifier(**PARAMS),
    }
    for name, estimator in models.items():
        estimator.fit(x[:, cols[name]], y)
    return models


def scores(root, day, venue, names, models, cols, binary=None):
    with np.load(file_path(root, day, venue), allow_pickle=False) as p:
        if p["names"].tolist() != names:
            raise ValueError("Unexpected inference schema")
        rows = np.flatnonzero(p["limit"].ravel() > 0)
        features = side_features(p["x"], names, rows)
    probs = {k: m.predict_proba(features[:, cols[k]])[:, 1] for k, m in models.items()}
    difference = 0.0
    if binary is not None:
        deployed = rust_score(binary, features)
        difference = float(np.max(np.abs(probs["full"] - deployed)))
        if difference > 1e-12:
            raise ArithmeticError("Rust probability differs from Python")
        probs["rust"] = deployed
    return rows, probs, difference


def run_fold(root: Path, i: int):
    train, test = list(folds())[i]
    if max(train) >= min(test) or set(train) & set(test):
        raise ValueError("Look-ahead in date split")
    out = root / "scores"
    out.mkdir(exist_ok=True, parents=True)
    x, y, names = training_rows(root, train)
    cols = columns(names)
    print(f"Fold {i + 1}. Fit {len(x):,} labelled fills through {train[-1]}", flush=True)
    models = fit(x, y, cols)
    counts = {"fit_labels": len(y), "fit_adverse": int(y.sum())}
    del x, y
    binary = out / f"model-{i}.bin"
    export_trees(models["full"], binary)
    cutoffs = {}
    for venue in VENUES:
        calibration = [scores(root, d, venue, names, models, cols)[1] for d in train[-3:]]
        cutoffs[venue] = {
            k: float(np.quantile(np.concatenate([a[k] for a in calibration]), KEEP)) for k in MODELS
        }
    info = dict(
        fold=i + 1,
        train_first=train[0],
        train_last=train[-1],
        test=list(test),
        features=names + ["side"],
        thresholds=cutoffs,
        scored=0,
        max_abs_error=0,
        decision_disagreements=0,
        **counts,
    )
    for day in test:
        for venue in VENUES:
            rows, preds, delta = scores(root, day, venue, names, models, cols, binary)
            cutoff = cutoffs[venue]["full"]
            different = (preds["full"] <= cutoff) != (preds["rust"] <= cutoff)
            if different.any():
                raise ArithmeticError("Quote mask mismatch")
            info["max_abs_error"] = max(delta, info["max_abs_error"])
            info["scored"] += len(rows)
            # The simulated full policy consumes the probabilities produced by Rust.
            preds["full"] = preds.pop("rust")
            np.savez(out / f"{day}-{venue}.npz", rows=rows, **preds)
        print(f"Fold {i + 1}. Scored {day} on both venues", flush=True)
    (out / f"fold-{i}.json").write_text(
        json.dumps(info, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    return info


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--threads", type=int, default=4, choices=range(1, 17))
    p.add_argument("--fold", type=int, choices=range(1, 7))
    args = p.parse_args()
    check_panel(args.cache)
    with (
        threadpool_limits(limits=1, user_api="blas"),
        threadpool_limits(limits=args.threads, user_api="openmp"),
    ):
        for i, _ in enumerate(folds()):
            if not args.fold or args.fold == i + 1:
                run_fold(args.cache, i)


if __name__ == "__main__":
    main()
