"""Walk forward through monthly model vintages. The strategy only sees prior closes."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor, HistGradientBoostingRegressor
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from archives import LOCK_DATE, SYMBOLS
from carry_book import Costs, combine_books, run_asset, stats
from carry_data import HORIZON, VALID, calendar, features, forward, offset

SEED = 151
MODELS = ("trees", "boost", "ridge")
GATES = ((38, 0), (57, 19), (76, 38))
CONTROL = "carry_28"


def model(name):
    if name == "trees":
        return ExtraTreesRegressor(
            n_estimators=96,
            max_depth=6,
            min_samples_leaf=35,
            max_features=0.65,
            n_jobs=1,
            random_state=SEED,
        )
    if name == "boost":
        return HistGradientBoostingRegressor(
            max_iter=60,
            max_leaf_nodes=7,
            min_samples_leaf=60,
            learning_rate=0.06,
            l2_regularization=5.0,
            early_stopping=False,
            random_state=SEED,
        )
    if name == "ridge":
        return make_pipeline(StandardScaler(), Ridge(alpha=400.0))
    raise KeyError(name)


def valid_training(dates, labels, refit):
    # Labels end at 01:00 on day t + 28. Leave at least one full day before refit.
    return (dates + HORIZON + 2 <= refit) & np.isfinite(labels)


def windows(days):
    start = calendar(days[0])
    if start.day != 1 or not np.all(np.diff(days) == 1):
        raise ValueError("Expect inclusive first day and contiguous window")
    while offset(start) <= days[-1]:
        nxt = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
        yield offset(start), min(offset(nxt), int(days[-1]) + 1)
        start = nxt


def forecasts(panel, start, models=MODELS):
    if tuple(d.symbol for d in panel) != SYMBOLS or panel[0].n != panel[1].n:
        raise ValueError("Expect aligned BTC and ETH panels")
    matrices = [features(d) for d in panel]
    dates, X = [np.concatenate([a[k] for a in matrices]) for k in (0, 1)]
    y = np.concatenate([forward(d, m[0]) for d, m in zip(panel, matrices, strict=True)])
    names = matrices[0][2]
    days = np.arange(offset(start), panel[0].n)
    test = dates >= days[0]
    scores = {name: np.full(len(dates), np.nan) for name in models}
    scores[CONTROL] = X[:, names.index(CONTROL)]
    scores["always"] = np.full(len(dates), 1_000.0)
    scores["cash"] = np.full(len(dates), -1_000.0)
    audit = []
    with threadpool_limits(limits=1):
        for first, stop in windows(days):
            train = valid_training(dates, y, first)
            predict = (dates >= first) & (dates < stop)
            if train.sum() < 900:
                raise ArithmeticError("Insufficient history")
            audit.append(
                {
                    "first": str(calendar(first)),
                    "last": str(calendar(stop - 1)),
                    "last_label_end": str(calendar(dates[train].max() + HORIZON)),
                    "train_n": int(train.sum()),
                    "scored_n": int(predict.sum()),
                }
            )
            for name in models:
                estimator = model(name)
                estimator.fit(X[train], np.clip(y[train], -300, 300))
                scores[name][predict] = estimator.predict(X[predict])
    if not all(np.isfinite(s[test]).all() for s in scores.values()):
        raise ValueError("Incomplete predictions")
    return (
        days,
        {k: v[test].reshape(len(panel), -1) for k, v in scores.items()},
        y[test].reshape(len(panel), -1),
        audit,
    )


def prediction_report(predictions, y):
    keep = np.isfinite(y)
    a = predictions[keep]
    actual = y[keep]
    return dict(
        n=int(keep.sum()),
        mae_bp=round(float(np.abs(a - actual).mean()), 4),
        mean_forecast_bp=round(float(a.mean()), 4),
        mean_gross_bp=round(float(actual.mean()), 4),
        correlation=round(float(np.corrcoef(a, actual)[0, 1]), 5)
        if a.std() > 0 and actual.std() > 0
        else None,
    )


def simulate(panel, days, signals, gate, costs=Costs()):
    books = [run_asset(d, days, row, gate, costs) for d, row in zip(panel, signals, strict=True)]
    return combine_books(books), books


def validate(panel):
    if any(d.n != offset(LOCK_DATE) for d in panel):
        raise ValueError("Selection requires the development archives only")
    days, signals, labels, audit = forecasts(panel, VALID)
    ranking = []
    for name, signal in signals.items():
        for gate in GATES if name in MODELS else GATES[:1]:
            book, leg = simulate(panel, days, signal, gate)
            summary = stats(book)
            utility = summary["return_pct"] - 0.5 * summary["hourly_dd_pct"]
            ranking.append(
                dict(
                    model=name, entry=gate[0], exit=gate[1], metrics=summary, objective=round(utility, 6)
                )
            )
    winner = max((row for row in ranking if row["model"] in MODELS), key=lambda row: row["objective"])
    return dict(
        period=[str(calendar(days[0])), str(calendar(days[-1]))],
        data={d.symbol: d.audit for d in panel},
        windows=audit,
        forecasts={name: prediction_report(signals[name], labels) for name in (*MODELS, CONTROL)},
        leaderboard=ranking,
        selected={k: winner[k] for k in ("model", "entry", "exit")},
    )
