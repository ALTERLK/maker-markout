"""Apply the specified correction to the existing December extension, with a fresh and a continuing account."""

from __future__ import annotations

import argparse
import csv
import json
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from acquire import ROOT, sha
from adaptive import REFERENCE
from adaptive_study import CHECK, slice_days
from archives import END, LOCK_DATE, SYMBOLS, input_path
from carry_data import calendar, offset
from delivery_archives import collect
from delivery_book import report, run_all
from delivery_design import save
from delivery_extension import COUNT, FILES, OUTPUT, RATES, THROUGH, extend, funding
from position_only import NAME
from positioning_data import FIELDS, filename, load, summary
from positioning_model import MODEL
from positioning_study import STUDY

FILES_EXTRA = ROOT / "evidence" / "positioning_extra_files.json"
REPORT = ROOT / "evidence" / "positioning_extra.json"
METHODS = (NAME, REFERENCE, MODEL, "longest", "perpetual")


def paths():
    return [
        filename(sym, calendar(t)) for t in range(offset(END), offset(THROUGH) - 2) for sym in SYMBOLS
    ]


def histories(cache):
    orig, details = load(cache, True)
    data = np.full((len(SYMBOLS), offset(THROUGH), len(FIELDS)), np.nan)
    data[:, : orig.shape[1]] = orig
    pins = json.loads(FILES_EXTRA.read_text(encoding="utf8"))
    if set(pins) != set(paths()):
        raise ValueError("Extra positioning scope mismatch")
    for a, sym in enumerate(SYMBOLS):
        for t in range(offset(END), offset(THROUGH) - 2):
            key = filename(sym, calendar(t))
            file = input_path(cache, key)
            if sha(file) != pins[key]["sha256"]:
                raise ValueError("Changed extension")
            with ZipFile(file) as z:
                if len(z.infolist()) != 1 or z.infolist()[0].file_size > 2_000_000:
                    raise ValueError("Unexpected payload")
                with z.open(z.namelist()[0]) as src:
                    data[a, t], _ = summary(
                        csv.DictReader(TextIOWrapper(src, encoding="utf-8-sig")), sym, calendar(t)
                    )
    return data, details


def calculate(cache):
    STUDY.check_design()
    prior = json.loads(OUTPUT.read_text(encoding="utf8"))["strategies"]
    files = json.loads(FILES.read_text(encoding="utf8"))
    rates = {s: funding(cache, s) for s in SYMBOLS}
    if json.loads(RATES.read_text(encoding="utf8")) != {s: v for s, (_, v) in rates.items()}:
        raise ValueError("December funding mismatch")
    panel = [extend(cache, s, files, rates[s][0]) for s in SYMBOLS]
    aux = histories(cache)
    s = STUDY.signals(panel, aux, LOCK_DATE)
    earlier = run_all(panel, slice_days(s, LOCK_DATE, END), METHODS)
    full = run_all(panel, s, METHODS)
    separate = run_all(panel, slice_days(s, END, THROUGH), METHODS)
    orig = json.loads(STUDY.result_file.read_text(encoding="utf8"))["cases"]["base"]
    summary = {}
    for tag in METHODS:
        old = earlier[tag][0]
        b = full[tag][0]
        if not all(orig[tag][k] == v for k, v in report(old).items()):
            raise ArithmeticError("Earlier result changed")
        ix = len(old.equity) - 1
        np.testing.assert_allclose(old.equity[:ix], b.equity[:ix], rtol=0, atol=1e-6)
        fresh = report(separate[tag][0])
        if tag in prior and (report(b) != prior[tag]["full"] or fresh != prior[tag]["restart"]):
            raise ArithmeticError("Published extension differs")
        summary[tag] = {
            "full": report(b),
            "restart": fresh,
            "through_dec20_2026_pp": round(float(b.daily[b.days >= offset(CHECK)].sum() / 1000), 6),
            "incremental_pp": round(float((b.daily.sum() - old.daily.sum()) / 1000), 6),
            "last_20_pp": round(float(b.daily[-COUNT:].sum() / 1000), 6),
            "switches_20": int(b.switches[-COUNT:].sum()),
        }
    return dict(
        full_days=len(s.days),
        earlier_days=len(old.days),
        extra_days=COUNT,
        first=str(END),
        last=str(calendar(offset(THROUGH) - 1)),
        source_digest=sha(FILES_EXTRA),
        comparison=summary,
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--fetch", action="store_true")
    p.add_argument("--initial", action="store_true")
    a = p.parse_args()
    if a.fetch:
        collect(a.cache, paths(), FILES_EXTRA, 3, a.initial)
    else:
        result = calculate(a.cache)
        save(REPORT, result, a.initial)
        for tag, row in result["comparison"].items():
            print(
                tag,
                row["full"]["return_pct"],
                row["through_dec20_2026_pp"],
                row["restart"]["return_pct"],
            )


if __name__ == "__main__":
    main()
