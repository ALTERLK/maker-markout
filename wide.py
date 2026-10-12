"""Stateful two-sided execution with an optional conditional net value filter."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.ensemble import ExtraTreesRegressor
from threadpoolctl import threadpool_limits

from acquire import DAYS, ROOT, VENUES
from features import US, grid
from sweeps import DEPTHS, FOLLOWUP, LOTS, TRANSFER

BASE = 100
SEED = 315
STALE_PENALTY = 10.0
PRIMARY = "12_100_positive"


def load_day(root, symbol, day):
    with np.load(root / "sweeps" / symbol / f"{day}.npz", allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def design(z):
    # Distance is fixed by the quoting policy. No post-decision fields enter.
    return np.column_stack([z["x"], z["depth"]])


def isolated(z):
    r = z["exit"] / z["entry"]
    exit_cost = np.where(z["passive"], 2.5, 6.0) + z["stale"] * STALE_PENALTY
    return (r - 1) * 1e4 * z["sign"] - 2.5 - r * exit_cost


def fit(history):
    samples, targets = [], []
    for z in history:
        ok = z["ms"] == BASE
        samples.append(design(z)[ok])
        targets.append(isolated(z)[ok])
    x = np.concatenate(samples)
    y = np.concatenate(targets)
    tree = ExtraTreesRegressor(
        n_estimators=128,
        max_features=0.7,
        max_depth=10,
        min_samples_leaf=12,
        random_state=SEED,
        n_jobs=1,
    )
    tree.fit(x, np.clip(y, -50, 50))
    return tree, len(y)


def fresh_ledger():
    return dict(
        round_trips=0,
        paired=0,
        passive_exits=0,
        stale=0,
        gross=0.0,
        entry_value=0.0,
        maker_value=0.0,
        taker_value=0.0,
        stale_cost=0.0,
        busy_seconds=0.0,
    )


def replay(z, mask, clock, lot):
    """At most one working pair or open position per instrument and venue."""
    v = fresh_ledger()
    for venue in range(len(VENUES)):
        chosen = np.flatnonzero(mask & (z["venue"] == venue))
        chosen = chosen[np.argsort(z["row"][chosen], kind="stable")]
        blocked = -1
        cur = 0
        while cur < len(chosen):
            i = chosen[cur]
            row = z["row"][i]
            cur += 1
            opposite = None
            if cur < len(chosen) and z["row"][chosen[cur]] == row:
                opposite = chosen[cur]
                cur += 1
                if z["sign"][i] != -z["sign"][opposite]:
                    raise ValueError("Two fills on the same quote side")
            if clock[row] <= blocked:
                continue
            entry = z["entry"][i]
            side = z["sign"][i]
            v["round_trips"] += 1
            if opposite is not None:
                if z["time_in"][opposite] < z["time_in"][i]:
                    i, opposite = opposite, i
                    entry = z["entry"][i]
                    side = z["sign"][i]
                out = z["entry"][opposite]
                v["maker_value"] += out * lot
                v["paired"] += 1
                done = z["time_in"][opposite]
            else:
                out = z["exit"][i]
                done = z["time_out"][i]
                if z["passive"][i]:
                    v["passive_exits"] += 1
                    v["maker_value"] += out * lot
                else:
                    v["taker_value"] += out * lot
                    if z["stale"][i]:
                        v["stale"] += 1
                        v["stale_cost"] += out * lot * STALE_PENALTY * 1e-4
            v["maker_value"] += entry * lot
            v["entry_value"] += entry * lot
            v["gross"] += lot * side * (out - entry)
            v["busy_seconds"] += (done - clock[row]) / US
            blocked = done + US
    return v


def record(rows, maker=2.0, taker=5.0, passive_drag=0.5, crossing=1.0):
    total = {k: sum(row[k] for row in rows) for k in fresh_ledger()}
    fees = (total["maker_value"] * maker + total["taker_value"] * taker) * 1e-4
    friction = (total["maker_value"] * passive_drag + total["taker_value"] * crossing) * 1e-4 + total[
        "stale_cost"
    ]
    net = total["gross"] - fees - friction
    return {
        **{k: int(v) if type(v) is int else round(float(v), 8) for k, v in total.items()},
        "fees": round(float(fees), 8),
        "slip_and_drag": round(float(friction), 8),
        "net": round(float(net), 8),
        "bp_per_entry": round(float(net * 1e4 / total["entry_value"]), 5)
        if total["entry_value"]
        else None,
    }


def study(root, symbol):
    history = [load_day(root, "BTCUSDT", day) for day in DAYS[:12]]
    panels = {}
    replication = symbol in FOLLOWUP
    primary = "24_100_positive" if replication else PRIMARY
    audit = []
    counts = np.zeros((2, 3), dtype=np.int64)
    for n in range(0, len(TRANSFER), 4):
        days = TRANSFER[n : n + 4]
        if DAYS[len(history) - 1] >= days[0]:
            raise ValueError("Overlapping train and evaluation")
        estimator, rows = fit(history)
        audit.append(
            dict(first=days[0], last=days[-1], last_train=DAYS[len(history) - 1], training_examples=rows)
        )
        for day in days:
            z = load_day(root, symbol, day)
            counts += z["counts"]
            scores = estimator.predict(design(z))
            clock = grid(day)
            for depth in (12, 24) if replication else DEPTHS:
                for ms in (100, 250):
                    candidates = (z["depth"] == depth) & (z["ms"] == ms)
                    for method in ("all", "positive") if replication else ("all", "positive", "trim"):
                        mask = candidates.copy()
                        if method == "positive":
                            mask &= scores > 0
                        elif method == "trim":
                            mask &= scores >= -5.0
                        label = f"{depth}_{ms}_{method}"
                        row = replay(z, mask, clock, LOTS[symbol])
                        panels.setdefault(label, []).append(row)
            history.append(load_day(root, "BTCUSDT", day))
    out = {}
    for key, ledgers in panels.items():
        rows = [record([x]) for x in ledgers]
        out[key] = dict(
            summary=record(ledgers),
            high_cost=record(ledgers, passive_drag=1.0, crossing=3.0),
            positive_dates=sum(r["net"] > 0 for r in rows),
            active_dates=sum(r["round_trips"] > 0 for r in rows),
            worst=min(r["net"] for r in rows),
            best=max(r["net"] for r in rows),
        )
    daily = [dict(day=day, **record([row])) for day, row in zip(TRANSFER, panels[primary], strict=True)]
    return dict(
        symbol=symbol,
        dates=list(TRANSFER),
        refits=audit,
        counts=counts.tolist(),
        source_rows=int(counts.sum()),
        results=out,
        primary=primary,
        daily=daily,
    ), panels


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--symbol", choices=LOTS, default="BTCUSDT")
    p.add_argument("--initial", action="store_true", help="Create the initial aggregate snapshot")
    args = p.parse_args()
    path = ROOT / "evidence" / f"wide_{args.symbol[:3].lower()}.json"
    with threadpool_limits(limits=1):
        report, _ = study(args.cache, args.symbol)
    for key, x in report["results"].items():
        a = x["summary"]
        print(key, a["round_trips"], x["active_dates"], a["bp_per_entry"], a["net"])
    text = json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.initial:
        with path.open("x", encoding="utf8", newline="\n") as f:
            f.write(text)
    elif text != path.read_text(encoding="utf8"):
        raise ValueError(f"Reproduction differs for {path.name}")


if __name__ == "__main__":
    main()
