"""Transfer the frozen positioning-only fit from two linear contracts to ten inverse markets."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from threadpoolctl import threadpool_limits

from acquire import ROOT, sha
from archives import END, LOCK_DATE, SYMBOLS
from carry import block_interval
from carry_data import calendar, offset
from carry_model import windows
from delivery_archives import collect as download
from delivery_design import save
from delivery_model import ROLL
from delivery_panel import load_chain
from inverse import CASES
from inverse_archives import ASSETS, TARGETS
from inverse_book import Incomplete, describe, simulate
from inverse_model import WINDOW, Scores
from inverse_panel import (
    CLOSE,
    FIRST,
    PERP,
    SPOT,
    START_MARK,
    clock,
    index,
    load,
    load_all,
)
from inverse_transfer import SOURCE_AUDIT, TEST_REPORT
from position_only import BOUND, NAME
from positioning_data import changes, filename
from positioning_data import load as history
from positioning_model import CROSS, HAIRCUT, REVIEW, collect, target
from reference_model import fit

SOURCE = ROOT / "evidence" / "positioning_other_files.json"
OUT = ROOT / "evidence" / "positioning_transfer.json"
CONTROL = "trailing28"
PLAIN = "prior"
METHODS = (NAME, CONTROL, PLAIN, "perpetual", "longest")


def paths():
    return [
        filename(s + "USDT", calendar(t))
        for t in range(offset(LOCK_DATE) - 30, offset(END) - 2)
        for s in ASSETS
    ]


def extras(cache):
    import csv
    from collections import Counter
    from datetime import date
    from io import TextIOWrapper
    from zipfile import ZipFile

    from archives import input_path
    from positioning_data import FIELDS, summary

    raw = json.loads(SOURCE.read_text(encoding="utf8"))
    if set(raw) != set(paths()):
        raise ValueError("Unexpected universe")
    state = np.full((len(ASSETS), offset(END), len(FIELDS)), np.nan)
    counts = Counter()
    for f, pin in raw.items():
        if pin is None:
            counts["missing"] += 1
            continue
        p = input_path(cache, f)
        if p.stat().st_size != pin["bytes"] or sha(p) != pin["sha256"]:
            raise ValueError("Archive changed")
        sym = f.split("/")[4]
        day = date.fromisoformat(f[-14:-4])
        with ZipFile(p) as z:
            if len(z.infolist()) != 1 or z.infolist()[0].file_size > 2_000_000:
                raise ValueError("Unexpected payload")
            with z.open(z.namelist()[0]) as src:
                values, stats = summary(
                    csv.DictReader(TextIOWrapper(src, encoding="utf-8-sig")), sym, day
                )
        state[ASSETS.index(sym[:-4]), offset(day)] = values
        counts.update(stats)
        counts["archives"] += 1
    return state, dict(counts)


def design_rows(panel, aux, days):
    """Only past inverse observations enter the projection matrix."""
    for a, (c, hist) in enumerate(zip(panel, aux, strict=True)):
        paid = c.rates * c.legs[SPOT].data[:, CLOSE] / c.legs[PERP].data[:, START_MARK] * 1e4
        cash = np.r_[0.0, np.cumsum(paid)]
        variation = np.r_[0.0, np.cumsum(abs(paid))]
        for d in days:
            t = d + offset(FIRST)
            xx, ok = changes(hist, t)
            h = d * 24
            per_day = np.clip((cash[h] - cash[h - 28 * 24]) / 28, -9, 9)
            scale = 1 + (variation[h] - variation[h - 28 * 24]) / 28
            for k in c.menu(d):
                tenor = k - d
                prem = c.spread[k][d] - tenor * per_day
                old = 0.5 * (prem + min(tenor - ROLL, WINDOW) * (c.spread[k][d] / tenor - per_day))
                yield (a, t, k, tenor, xx, ok, scale, np.clip(prem, -CROSS, CROSS), old)


def transfer(source, panel, aux):
    days = np.arange(index(LOCK_DATE), index(END))
    a, t, k, tenor, x, ok, scale, prior, ref = [
        np.asarray(u) for u in zip(*design_rows(panel, aux, days), strict=True)
    ]
    out = [dict(asof=str(calendar(d))) for d, _ in windows(days + offset(FIRST))]
    first_day = offset(LOCK_DATE)
    vals = []
    z = source.x[:, -5:]
    end = source.day + source.life
    for n in REVIEW:
        value = target(source, n)
        ratio = np.sqrt(np.minimum(source.life, n) * (source.expiry - source.day + 28) * source.scale)
        next_scale = np.sqrt(np.minimum(n, tenor - ROLL) * (tenor + 28) * scale)
        scored = np.full(len(a), np.nan)
        for (left, right), log in zip(windows(days + offset(FIRST)), out, strict=True):
            good = np.isfinite(value) & (end + 2 <= left)
            test = (t >= left) & (t < right)
            log[f"review_{n}"] = dict(
                latest=str(calendar(end[good].max())), train=int(good.sum()), score=int(test.sum())
            )
            if not test.any():
                continue
            w = 2.0 ** ((end[good] - left) / 365)
            y = (value[good] - source.prior[good]) / ratio[good]
            mu = np.average(z[good], axis=0, weights=w)
            pred = fit(z[good] - mu, y, w, x[test] - mu, False)
            scored[test] = prior[test] + next_scale[test] * pred
        if not np.isfinite(scored).all():
            raise ArithmeticError("Missing transfer decision")
        vals.append(scored)
    v = {NAME: 2 * HAIRCUT * np.mean(vals, axis=0), CONTROL: ref, PLAIN: 2 * HAIRCUT * prior}
    scores = {}
    for label, vec in v.items():
        acts = [[{} for _ in days] for _ in panel]
        for j in range(len(t)):
            acts[a[j]][t[j] - first_day][int(k[j])] = float(vec[j])
        scores[label] = acts
    coverage = {
        c.asset: dict(total=int(sum(a == i)), complete=int(sum((a == i) & (ok == 5))))
        for i, c in enumerate(panel)
    }
    return Scores(days, scores, out, coverage, {})


def report(panel, s, old):
    published = json.loads(old.read_text(encoding="utf8"))
    cases = {}
    for title, assumption in CASES.items():
        completed = {}
        incomplete = {}
        pnl = {}
        for key in METHODS:
            try:
                b, parts = simulate(panel, s, key, assumption)
            except Incomplete as e:
                incomplete[key] = str(e)
                continue
            data = describe(b)
            pnl[key] = b.pnl
            after = s.days >= BOUND - offset(FIRST)
            if key in (CONTROL, "perpetual", "longest"):
                prev = published["cases"][title]["complete"][key]
                if not all(prev[k] == v for k, v in data.items()):
                    raise ValueError("Historical control changed")
            completed[key] = {
                **data,
                "by_asset": {c.asset: describe(v)["net"] for c, v in zip(panel, parts, strict=True)},
                "year_pp": {
                    "2025": round(float(b.pnl[~after].sum()) / 1000, 6),
                    "2026": round(float(b.pnl[after].sum()) / 1000, 6),
                },
            }
        summary = {"complete": completed, "incomplete": incomplete}
        if NAME in completed and CONTROL in completed:
            diff = pnl[NAME] - pnl[CONTROL]
            summary["excess_pp"] = round(float(diff.sum()) / 1000, 6)
            summary["excess_2026_pp"] = round(float(diff[after].sum()) / 1000, 6)
            if title == "base":
                summary["paired_bands_pp"] = {
                    str(k): block_interval(diff, length=k) for k in (28, 56, 91)
                }
                months = {}
                for day, val in zip(s.days, diff, strict=True):
                    label = str(clock(day))[:7]
                    months[label] = months.get(label, 0.0) + float(val)
                summary["month_pp"] = {k: round(val / 1000, 6) for k, val in months.items()}
        cases[title] = summary
    return dict(cases=cases, windows=s.audit, coverage=s.errors)


def run(cache):
    hi, _ = history(cache, True)
    wider, coverage = extras(cache)
    linear = [load_chain(cache, s, True) for s in SYMBOLS]
    source = collect(linear, hi)
    result = dict(archive_digest=sha(SOURCE), auxiliary=coverage, model=NAME, control=CONTROL)
    for key, panels, aux, old in [
        ("btc_eth", [load(cache, s, True) for s in TARGETS], hi, TEST_REPORT),
        ("other_eight", load_all(cache, True), wider, SOURCE_AUDIT),
    ]:
        with threadpool_limits(limits=1):
            scores = transfer(source, panels, aux)
        ans = report(panels, scores, old)
        result[key] = ans
        b = ans["cases"]["base"]
        print(
            key,
            {k: r["return_pct"] for k, r in b["complete"].items()},
            b.get("excess_2026_pp"),
            flush=True,
        )
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--fetch", action="store_true")
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--initial", action="store_true")
    p.add_argument("--jobs", type=int, default=4, choices=range(1, 7))
    a = p.parse_args()
    if a.fetch:
        download(a.cache, paths(), SOURCE, a.jobs, a.initial, allow_absent=True)
    else:
        save(OUT, run(a.cache), a.initial)


if __name__ == "__main__":
    main()
