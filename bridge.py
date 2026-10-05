"""Export a fitted, numeric-only histogram tree ensemble to a small Rust scorer."""

from __future__ import annotations

import os
import struct
import subprocess
from pathlib import Path

import numpy as np

from acquire import ROOT


def export_trees(model, path):
    """The pinned scikit-learn version exposes these fields on TreePredictor nodes."""
    if model.n_trees_per_iteration_ != 1 or model.classes_.tolist() != [0, 1]:
        raise ValueError("Expected a binary zero/one probability model")
    with path.open("wb") as out:
        out.write(
            struct.pack(
                "<4sIId",
                b"MM01",
                model.n_features_in_,
                model.n_iter_,
                float(model._baseline_prediction.item()),
            )
        )
        for (tree,) in model._predictors:
            nodes = tree.nodes
            out.write(struct.pack("<I", len(nodes)))
            for node in nodes:
                if node["is_categorical"]:
                    raise ValueError("Categorical splits are not supported")
                out.write(
                    struct.pack(
                        "<IIIddB",
                        int(node["feature_idx"]),
                        int(node["left"]),
                        int(node["right"]),
                        float(node["num_threshold"]),
                        float(node["value"]),
                        int(node["is_leaf"]),
                    )
                )


def scorer():
    target = Path(os.environ.get("CARGO_TARGET_DIR", ROOT / "target"))
    return (target / "release" / ("score-quotes.exe" if os.name == "nt" else "score-quotes")).resolve()


def rust_score(binary_model, x):
    if not np.isfinite(x).all():
        raise ValueError("Finite inference features required")
    proc = subprocess.run(
        [str(scorer()), str(binary_model)],
        input=x.astype("<f4", copy=False).tobytes(order="C"),
        stdout=subprocess.PIPE,
        check=True,
    )
    result = np.frombuffer(proc.stdout, dtype="<f8")
    if len(result) != len(x) or not np.isfinite(result).all():
        raise ValueError("Unexpected inference result")
    return result
