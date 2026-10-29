"""Test term selection under equal capital and identical trade frictions."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable

from acquire import ROOT, sha
from adaptive import CONTROLS, REFERENCE
from adaptive import build as previous
from adaptive_audit import OUT as EARLIER
from adaptive_audit import matches
from adaptive_study import CHECK, FIRST, HURDLE, audit_old, review, slice_days
from adaptive_study import RESULT as CORRECTION
from archives import DEV, END, LOCK_DATE, SYMBOLS, TEST
from carry_data import VALID, calendar, offset
from delivery_book import BASE, run_all
from delivery_checks import reconstruct
from delivery_design import STRESS, save
from delivery_evaluate import SCENARIOS, gap, paired, periods
from delivery_minutes import CASES, read_minutes, requested, verify_volume
from delivery_panel import load_chain


@dataclass(frozen=True)
class Study:
    stem: str
    model: str
    plain: str
    local: str
    contrasts: tuple[str, ...]
    registry: Callable
    builder: Callable
    get_feeds: Callable

    @property
    def design_file(self):
        return ROOT / "evidence" / f"{self.stem}_design.json"

    @property
    def result_file(self):
        return ROOT / "evidence" / f"{self.stem}.json"

    @property
    def checks_file(self):
        return ROOT / "evidence" / f"{self.stem}_checks.json"

    @property
    def comparisons(self):
        return (REFERENCE, self.plain, self.local, "fast", "average_trailing7", "longest", "perpetual")

    @property
    def core(self):
        return (self.model, *self.comparisons)

    @property
    def field(self):
        return (*self.contrasts, "fast", *CONTROLS)

    def signals(self, panel, feeds, start):
        s = self.builder(panel, feeds, start)
        before = previous(panel, start)
        if list(s.days) != list(before.days):
            raise ValueError("Changed evaluation dates")
        s.values.update(before.values)
        return s

    def row(self, b, n):
        r = review(b, n)
        del r["vs_same_window_pp"]
        r["vs_no_fit_pp"] = round(float((b[n][0].daily - b[self.plain][0].daily).sum()) / 1000, 6)
        return r

    def summary(self, books):
        return {n: self.row(books, n) for n in books}

    def design(self, panel, feeds):
        if any(c.d.n != offset(LOCK_DATE) for c in panel):
            raise ValueError("Development boundary crossed")
        s = self.signals(panel, feeds, FIRST)
        records = {}
        for first, last, how, label in [
            *((date(y, 1, 1), date(y + 1, 1, 1), BASE, str(y)) for y in (2022, 2023, 2024)),
            (VALID, LOCK_DATE, BASE, "joint"),
            (VALID, LOCK_DATE, STRESS, "adverse"),
        ]:
            rows = run_all(panel, slice_days(s, first, last), self.field, how)
            records[label] = self.summary(rows)
        return dict(
            chosen=self.model,
            benchmark=REFERENCE,
            source_digest=sha(self.registry(DEV)),
            comparisons=records,
            windows=s.vintages,
            errors=s.accuracy,
        )

    def check_design(self):
        info = json.loads(self.design_file.read_text(encoding="utf8"))
        if (
            info["chosen"] != self.model
            or info["benchmark"] != REFERENCE
            or info["source_digest"] != sha(self.registry(DEV))
        ):
            raise ValueError("Development record mismatch")

    def success(self, comps, stress):
        m = comps[REFERENCE]
        return all(
            [
                m["excess_pp"] >= HURDLE,
                m["by_year_pp"]["2026"] > 0,
                comps[self.plain]["excess_pp"] > 0,
                stress[self.model]["vs_28_pp"] > 0,
            ]
        )

    def evaluate(self, panel, feeds):
        self.check_design()
        if any(c.d.n != offset(END) for c in panel):
            raise ValueError("Unexpected last month")
        s = self.signals(panel, feeds, LOCK_DATE)
        base = run_all(panel, s, self.field)
        audit_old(base)
        old = json.loads(CORRECTION.read_text(encoding="utf8"))["cases"]["base"]
        for n in ("fast", *CONTROLS):
            if review(base, n) != old[n]:
                raise ArithmeticError(f"Prior result not reproduced for {n}")
        cases = {"base": self.summary(base)}
        for label, cost in SCENARIOS.items():
            if label != "base":
                cases[label] = self.summary(run_all(panel, s, (*self.core, "same_window28"), cost))
        cases["restart_2026"] = self.summary(
            run_all(panel, slice_days(s, CHECK, END), (*self.core, "same_window28"))
        )
        b = base[self.model][0]
        comps = {n: paired(b, base[n][0], s.days) for n in self.comparisons}
        data = {}
        for name, (book, _) in base.items():
            mask = book.days >= offset(CHECK)
            data[name] = {
                "2025": round(float(book.daily[~mask].sum()) / 1000, 6),
                "2026": round(float(book.daily[mask].sum()) / 1000, 6),
            }
        return dict(
            chosen=self.model,
            benchmark=REFERENCE,
            days=len(s.days),
            first=str(calendar(s.days[0])),
            last=str(calendar(s.days[-1])),
            source_digest=sha(self.registry(TEST)),
            design_digest=sha(self.design_file),
            cases=cases,
            contributions_pp=data,
            comparisons=comps,
            hurdle_pp=HURDLE,
            passed=self.success(comps, cases["adverse"]),
            windows=s.vintages,
            errors=s.accuracy,
            monthly=periods(s.days, base, self.model),
        )

    def audit(self, cache):
        self.check_design()
        tag = self.model
        panel = [load_chain(cache, a, True) for a in SYMBOLS]
        s = self.signals(panel, self.get_feeds(cache, True), LOCK_DATE)
        names = self.core
        books = run_all(panel, s, names)
        published = json.loads(self.result_file.read_text(encoding="utf8"))
        old = json.loads(EARLIER.read_text(encoding="utf8"))
        total = 0
        for name, (b, parts) in books.items():
            if abs(b.daily.sum() - published["cases"]["base"][name]["net"]) > 1e-6:
                raise ArithmeticError("Inconsistent hourly result")
            for c, leg in zip(panel, parts, strict=True):
                total += reconstruct(c, leg, BASE)[0]
        minute = read_minutes(cache, requested(panel, books, names))
        peak = verify_volume(panel, books, minute, names)
        execution = {}
        for label, case in CASES.items():
            result = {n: matches(panel, books[n][1], minute, case) for n in names}
            for n in (REFERENCE, "perpetual", "longest", "fast"):
                if result[n] != old["minute"][label][n]:
                    raise ArithmeticError("Minute benchmark changed")
            execution[label] = result
            print(
                label,
                {
                    n: (row.get("return_pct"), row.get("contribution_2026_pp"))
                    for n, row in result.items()
                    if n in (self.model, REFERENCE)
                },
                flush=True,
            )
        starts = []
        for day in s.days:
            when = calendar(day)
            if when.day != 1:
                continue
            rows = run_all(panel, slice_days(s, when, END), (tag, REFERENCE))
            starts.append(
                dict(
                    first=str(when),
                    days=len(rows[tag][0].days),
                    gap_pp=gap(rows[tag][0], rows[REFERENCE][0]),
                )
            )
        return dict(hourly_pairs=total, peak_share_pct=peak, minute=execution, restarts=starts)

    def cli(self, fixed=None):
        p = argparse.ArgumentParser(description=__doc__)
        if fixed is None:
            p.add_argument("task", choices=("design", "evaluate", "audit"))
        p.add_argument("--cache", type=Path, default=ROOT / "local")
        p.add_argument("--initial", action="store_true")
        a = p.parse_args()
        action = fixed or a.task
        if action == "audit":
            save(self.checks_file, self.audit(a.cache), a.initial)
            return
        test = action == "evaluate"
        panel = [load_chain(a.cache, s, test) for s in SYMBOLS]
        feeds = self.get_feeds(a.cache, test)
        result = self.evaluate(panel, feeds) if test else self.design(panel, feeds)
        save(self.result_file if test else self.design_file, result, a.initial)
        if test:
            print(self.model, result["passed"], result["comparisons"][REFERENCE])
        else:
            print(self.model, {k: v[self.model]["return_pct"] for k, v in result["comparisons"].items()})
