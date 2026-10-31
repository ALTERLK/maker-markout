"""Check whether the largest observed ML lead survives a search across published variants."""

import argparse
import json

import numpy as np

from acquire import ROOT
from delivery_design import save

EVIDENCE = ROOT / "evidence"
OUT = EVIDENCE / "selection.json"
REFERENCE = "average_trailing28"
FOCUS = "position_only"
FAMILIES = {
    "delivery": ("ridge", "spread_ridge", "average_ridge"),
    "adaptive": ("funding", "curve", "joint", "fast", "blend"),
    "reference": ("centred", "cross_venue", "funding_only", "roll_only", "single_venue"),
    "positioning": (
        "switch_value",
        "without_positioning",
        "position_only",
        "uncentred",
        "weekly_value",
        "no_haircut",
        "strong_haircut",
    ),
}
REPS = 20000
SEED = 1809


def load():
    tags = []
    cols = []
    months = None
    for study, methods in FAMILIES.items():
        rows = json.loads((EVIDENCE / (study + ".json")).read_text(encoding="utf8"))["monthly"]
        check = [(r["month"], r["days"], r["pnl"][REFERENCE]) for r in rows]
        if months is None:
            months = check
        if months != check:
            raise ValueError("Unaligned timing or benchmark")
        for key in methods:
            cols.append([(r["pnl"][key] - r["pnl"][REFERENCE]) / 1000 for r in rows])
            tags.append(key)
    if len(set(tags)) != len(tags):
        raise ValueError("Repeated model")
    return tags, np.array(cols).T, [m for m, _, _ in months]


def null_test(matrix, index, block, reps=REPS, seed=SEED):
    """Circular paired month blocks. Each series is centred under the joint null."""
    n, m = matrix.shape
    if not 1 <= block < n or m < 1 or reps < 1:
        raise ValueError("Unexpected sample or block size")
    dif = matrix - matrix.mean(axis=0, keepdims=True)
    rng = np.random.default_rng(seed)
    observed = matrix.sum(axis=0)
    raw = adjusted = maximum = 0
    focus = observed[index]
    for start in range(0, reps, 250):
        batch = min(250, reps - start)
        head = rng.integers(0, n, (batch, (n + block - 1) // block))
        idx = ((head[:, :, None] + np.arange(block)) % n).reshape(batch, -1)[:, :n]
        null = dif[idx].sum(axis=1)
        peak = null.max(axis=1)
        raw += int((null[:, index] >= focus - 1e-10).sum())
        adjusted += int((peak >= focus - 1e-10).sum())
        maximum += int((peak >= observed.max() - 1e-10).sum())

    def p(x):
        return round((x + 1) / (reps + 1), 6)

    return {"one_sided": p(raw), "search_adjusted": p(adjusted), "family_max": p(maximum)}


def study():
    tags, matrix, months = load()
    focus = tags.index(FOCUS)
    x = matrix[:, focus]
    ranked = {k: round(float(col.sum()), 6) for k, col in zip(tags, matrix.T, strict=True)}
    return {
        "models": len(tags),
        "months": len(months),
        "seed": SEED,
        "reps": REPS,
        "focus": FOCUS,
        "benchmark": REFERENCE,
        "best": max(ranked, key=ranked.get),
        "relative_pp": ranked,
        "omit_one_month_pp": {k: round(float(x.sum() - v), 6) for k, v in zip(months, x, strict=True)},
        "monthly_block_null": {str(n): null_test(matrix, focus, n) for n in (1, 2, 3, 6)},
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--initial", action="store_true")
    args = p.parse_args()
    result = study()
    save(OUT, result, args.initial)
    print(result["models"], result["best"], result["monthly_block_null"])
