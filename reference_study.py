"""Compare the original 28-day rule to a multi-horizon cross-exchange model."""

from hedge_study import Study
from reference_data import registry
from reference_model import CONTRASTS, HOME, MODEL, PLAIN, build
from reference_panel import load_reference

STUDY = Study("reference", MODEL, PLAIN, HOME, CONTRASTS, registry, build, load_reference)
success = STUDY.success

if __name__ == "__main__":
    STUDY.cli()
