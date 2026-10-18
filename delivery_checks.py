"""Rebuild marked wealth and challenge a strategy that may depend on its entry date."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

import numpy as np

from acquire import ROOT
from archives import END, LOCK_DATE, SYMBOLS
from carry_data import CLOSE, OPEN, calendar, offset
from delivery_book import BASE, combine, common_path, report, run, run_all
from delivery_design import PRIMARY, RESULT, build, save
from delivery_evaluate import CHECKS, SCENARIOS, gap, locked, pct
from delivery_extension import FILES, extend, funding
from delivery_model import ROLL, choose
from delivery_panel import PERP, SPOT, load_chain

OUT = ROOT / "evidence" / "delivery_checks.json"


def reconstruct(c, b, cost):
    """Pay for spot and book the short as synthetic sale proceeds and a liability."""
    cash = b.initial
    pos = {}
    orders = dict(b.orders)
    if len(orders) != len(b.orders):
        raise ArithmeticError("Overlapping batches")
    start = int(b.days[0]) * 24
    err = 0.0
    for ix in range(len(b.equity)):
        h = start + ix
        cash -= pos.get(PERP, 0.0) * c.d.mark[h, OPEN] * c.d.rates[h]
        for k, delta in orders.get(h, {}).items():
            slip = (cost.delivery_slip if k > 0 else cost.slip) * 0.0001
            fee = (cost.spot if k == -1 else cost.future) * 0.0001
            px = c.legs[k].bars[h, OPEN] * (1 + slip if delta > 0 else 1 - slip)
            cash -= delta * px + abs(delta) * px * fee
            pos[k] = pos.get(k, 0.0) + delta
            if abs(pos[k]) < 1e-9:
                del pos[k]
        if abs(sum(pos.values())) > 1e-9 or any(k >= 0 and q > 0 for k, q in pos.items()):
            raise ArithmeticError("Broken hedge")
        trade = mark = cash
        for k, q in pos.items():
            trade += q * c.legs[k].bars[h, CLOSE]
            mark += q * c.legs[k].marks[h, CLOSE]
        if not np.isfinite([trade, mark]).all():
            raise ArithmeticError("Unavailable valuation")
        err = max(err, abs(trade - b.equity[ix]), abs(mark - b.marked[ix]))
    if pos or err > 1e-6:
        raise ArithmeticError("Position or ledger mismatch")
    return len(b.equity), err


def origins(panel, f):
    """Reuse the original vintage on each date, restart every month from cash."""
    key = locked()
    names = (key, PRIMARY, "longest", "average_trailing28")
    result = []
    for idx, day in enumerate(f.days):
        if calendar(day).day != 1:
            continue
        g = replace(
            f,
            days=f.days[idx:],
            values={k: [a[idx:] for a in f.values[k]] for k in (key, "average_trailing28")},
            actual=f.actual[:, idx:],
        )
        books = run_all(panel, g, names)
        a, control = books[key][0], books[PRIMARY][0]
        result.append(
            dict(
                first=str(calendar(day)),
                days=len(g.days),
                excess_pp=gap(a, control),
                switches=int(a.switches.sum()),
                returns_pct={k: pct(x[0].daily.sum()) for k, x in books.items()},
            )
        )
    return result


def maturity_control(panel, f):
    # Preserve the first allocation, ignore new forecasts and revert permanently
    # to the perpetual at the mandatory roll. This isolates discretionary exits.
    key = locked()
    blocks = []
    for i, c in enumerate(panel):
        day = int(f.days[0])
        first = f.values[key][i][0]
        expiry = choose(c, day, None, first, BASE.one_way)
        rules = [first] + [
            ("hold", 0.0) if expiry and expiry - d > ROLL else PRIMARY for d in f.days[1:]
        ]
        pos, _ = common_path(c, f.days)
        blocks.append(run(c, f.days, pos, rules))
    return report(combine(blocks))


def append_test(cache, f, base):
    """Fit with 20 more days and compare all earlier scores and nonterminal orders."""
    pins = json.loads(FILES.read_text(encoding="utf8"))
    extra = [extend(cache, s, pins, funding(cache, s)[0]) for s in SYMBOLS]
    g = build(extra, LOCK_DATE)
    name = locked()
    books = run_all(extra, g, (name, PRIMARY))
    limit = offset(END) * 24 - 1
    n = 0
    worst = 0.0
    for i in range(len(extra)):
        for a, b in zip(f.values[name][i], g.values[name][i][: len(f.days)], strict=True):
            if a.keys() != b.keys():
                raise ArithmeticError("Retroactive menu change")
            for k in a:
                worst = max(worst, abs(a[k] - b[k]))
                n += 1
        for tag in (name, PRIMARY):
            old = base[tag][1][i]
            later = books[tag][1][i]
            for path in ("equity", "marked"):
                np.testing.assert_allclose(
                    getattr(old, path)[:-1],
                    getattr(later, path)[: len(old.equity) - 1],
                    atol=1e-6,
                    rtol=0,
                )
            if [x for x in old.orders if x[0] < limit] != [x for x in later.orders if x[0] < limit]:
                raise ArithmeticError("Retroactive order change")
    if worst > 1e-7:
        raise ArithmeticError("Historical score changed")
    return dict(
        contract_scores=n, score_tolerance_bp=1e-7, preclose_hours_per_sleeve=len(f.days) * 24 - 1
    )


def run_checks(cache):
    name = locked()
    expected = json.loads(RESULT.read_text(encoding="utf8"))
    panel = [load_chain(cache, s, True) for s in SYMBOLS]
    f = build(panel, LOCK_DATE)
    total = 0
    exposure = 0
    largest = 0.0
    out = {}
    for scenario, cost in SCENARIOS.items():
        names = (name, *CHECKS) if scenario == "base" else (name, PRIMARY, "near", "far", "longest")
        books = run_all(panel, f, names, cost)
        ref = expected["summary"] if scenario == "base" else expected["stress"][scenario]
        if scenario == "base":
            out["append"] = append_test(cache, f, books)
        for tag, (book, sleeves) in books.items():
            np.testing.assert_allclose(book.daily.sum(), ref[tag]["net"], atol=1e-6, rtol=0)
            for c, b, control in zip(panel, sleeves, books[PRIMARY][1], strict=True):
                spot = [(h, round(z[SPOT], 8)) for h, z in b.orders if SPOT in z]
                path = [(h, round(z[SPOT], 8)) for h, z in control.orders if SPOT in z]
                if spot != path or b.missing.sum():
                    raise ArithmeticError("Unmatched schedule")
                n, error = reconstruct(c, b, cost)
                total += n
                exposure += 1
                largest = max(largest, error)
    print("Reconciled", total, "hourly records, worst difference", largest)
    out["audit"] = dict(hourly_pairs=total, paths=exposure, absolute_tolerance_usdt=1e-6)
    out["first_contract_then_perp"] = maturity_control(panel, f)
    out["origins"] = origins(panel, f)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, default=ROOT / "local")
    p.add_argument("--initial", action="store_true")
    args = p.parse_args()
    out = run_checks(args.cache)
    save(OUT, out, args.initial)
    print("Starts ahead", sum(r["excess_pp"] > 0 for r in out["origins"]), "of", len(out["origins"]))


if __name__ == "__main__":
    main()
