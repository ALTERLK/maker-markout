"""Timestamp checks and conservative availability for trade positioning inputs."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from datetime import date, timedelta
from io import TextIOWrapper
from pathlib import Path
from zipfile import ZipFile

import numpy as np

from acquire import ROOT, sha
from archives import DEV, END, LOCK_DATE, SYMBOLS, TEST, input_path
from carry_data import offset
from delivery_archives import collect

FIRST = date(2021, 4, 1)
PERIODS = {DEV: (FIRST, LOCK_DATE), TEST: (LOCK_DATE, END)}
FIELDS = ("sum_open_interest", "sum_toptrader_long_short_ratio", "count_long_short_ratio")
MIN_COVER = 144


def filename(sym, day):
    return f"futures/um/daily/metrics/{sym}/{sym}-metrics-{day}.zip"


def paths(part):
    a, b = PERIODS[part]
    return [filename(sym, a + timedelta(days=i)) for i in range((b - a).days) for sym in SYMBOLS]


def registry(part):
    return ROOT / "evidence" / f"positioning_{part}_files.json"


def summary(records, sym, day):
    grid = np.full((288, len(FIELDS)), np.nan)
    counts = Counter()
    seen = set()
    conflicted = set()
    prior = -1
    for row in records:
        if row["symbol"] != sym or row["create_time"][:10] != str(day):
            raise ValueError("Wrong symbol or date in positioning input")
        time = row["create_time"][11:19]
        hour, minute, sec = map(int, time.split(":"))
        if hour >= 24 or minute >= 60 or sec or minute % 5:
            raise ValueError("Off-grid observation")
        j = hour * 12 + minute // 5
        val = np.array([float(row[k] or "nan") for k in FIELDS])
        val[~np.isfinite(val) | (val <= 0)] = np.nan
        counts["rows"] += 1
        counts["out_of_order"] += int(j < prior)
        prior = j
        if j in seen:
            counts["repeats"] += 1
            if j not in conflicted and not np.array_equal(grid[j], val, equal_nan=True):
                conflicted.add(j)
                grid[j] = np.nan
            continue
        grid[j] = val
        seen.add(j)
    counts["conflicting_slots"] = len(conflicted)
    enough = np.isfinite(grid).sum(axis=0) >= MIN_COVER
    out = np.full(len(FIELDS), np.nan)
    if enough.any():
        out[enough] = np.log(np.nanmedian(grid[:, enough], axis=0))
    return out, counts


def load(cache, evaluation=False):
    size = offset(END if evaluation else LOCK_DATE)
    history = np.full((len(SYMBOLS), size, len(FIELDS)), np.nan)
    coverage = {}
    for part in (DEV, TEST) if evaluation else (DEV,):
        pins = json.loads(registry(part).read_text(encoding="utf8"))
        if set(pins) != set(paths(part)):
            raise ValueError("Positioning file scope changed")
        counts = Counter()
        for file, pin in sorted(pins.items()):
            if pin is None:
                counts["unavailable"] += 1
                continue
            p = input_path(cache, file)
            if p.stat().st_size != pin["bytes"] or sha(p) != pin["sha256"]:
                raise ValueError("Changed positioning data")
            sym = file.split("/")[4]
            day = date.fromisoformat(file[-14:-4])
            counts["archives"] += 1
            with ZipFile(p) as z:
                if len(z.infolist()) != 1 or z.infolist()[0].file_size > 2_000_000:
                    raise ValueError("Unexpected payload")
                with z.open(z.namelist()[0]) as f:
                    values, report = summary(
                        csv.DictReader(TextIOWrapper(f, encoding="utf-8-sig")), sym, day
                    )
            history[SYMBOLS.index(sym), offset(day)] = values
            counts.update(report)
            for k, v in zip(FIELDS, values, strict=True):
                counts[k + "_days"] += int(np.isfinite(v))
        coverage[part] = dict(counts)
    return history, coverage


def changes(history, t):
    # At midnight, the most recent fully usable day ends 24h earlier.
    if t < 30:
        raise ValueError("Insufficient lookback")
    a = history[t - 2]
    wk = a - history[t - 9]
    month = a - history[t - 30]
    delta = np.array([wk[1], month[1], wk[2], month[2], wk[0]])
    return np.where(np.isfinite(delta), delta, 0.0), int(np.isfinite(delta).sum())


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("part", choices=PERIODS)
    cli.add_argument("--cache", type=Path, default=ROOT / "local")
    cli.add_argument("--initial", action="store_true")
    cli.add_argument("--jobs", type=int, default=4, choices=range(1, 7))
    a = cli.parse_args()
    collect(a.cache, paths(a.part), registry(a.part), a.jobs, a.initial, allow_absent=True)


if __name__ == "__main__":
    main()
