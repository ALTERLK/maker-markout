"""Joint date bootstrap and concentration checks for the fixed follow-up rule."""

from __future__ import annotations

import json
import random
from math import floor

from acquire import ROOT


def ratio(rows):
    denominator = sum(x["entry_value"] for x in rows)
    if denominator <= 0:
        return None
    return sum(x["net"] for x in rows) * 1e4 / denominator


def pct(xs, p):
    point = (len(xs) - 1) * p
    lo = floor(point)
    return xs[lo] + (xs[min(lo + 1, len(xs) - 1)] - xs[lo]) * (point - lo)


def summarise(daily, reps=10000):
    if len(daily) != 2 or not daily[0] or [a["day"] for a in daily[0]] != [b["day"] for b in daily[1]]:
        raise ValueError("Keep both instruments on the same dates")
    overall = [ratio(b) for b in daily]
    if None in overall:
        raise ValueError("No trading in an entire instrument")
    no_best = []
    for series in daily:
        top = max(range(len(series)), key=lambda i: series[i]["net"])
        q = ratio(series[:top] + series[top + 1 :])
        no_best.append(None if q is None else round(q, 6))
    rng = random.Random(27311)
    n = len(daily[0])
    draws = []
    for _ in range(reps):
        idx = [rng.randrange(n) for _ in range(n)]
        vals = [ratio([a[i] for i in idx]) for a in daily]
        if None not in vals:
            draws.append(sum(vals) / 2)
    draws.sort()
    return dict(
        symbols=["SOLUSDT", "XRPUSDT"],
        dates=n,
        draws=reps,
        empty_draws=reps - len(draws),
        net_bp=[round(v, 6) for v in overall],
        without_best_date_bp=no_best,
        both_positive=bool(min(overall) > 0),
        mean_bp=round(sum(overall) / 2, 6),
        date_interval_bp=[round(pct(draws, p), 6) for p in (0.025, 0.975)],
    )


def from_evidence():
    return summarise(
        [
            json.loads((ROOT / "evidence" / f"wide_{name}.json").read_text(encoding="utf8"))["daily"]
            for name in ("sol", "xrp")
        ]
    )


if __name__ == "__main__":
    print(json.dumps(from_evidence(), sort_keys=True, indent=2))
