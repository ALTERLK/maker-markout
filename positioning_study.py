"""Evaluate the value of delaying a switch with lagged positioning data."""

from hedge_study import Study
from positioning_data import load, registry
from positioning_model import CONTRASTS, HOME, MODEL, PLAIN, build


def augmented(panel, data, first):
    history, coverage = data
    out = build(panel, history, first)
    out.accuracy["coverage"] = coverage
    return out


STUDY = Study("positioning", MODEL, PLAIN, HOME, CONTRASTS, registry, augmented, load)

if __name__ == "__main__":
    STUDY.cli()
