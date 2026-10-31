"""Offline cross-checks for the exploratory correction, participation and transfer studies."""

from switch_figure import check as check_figure
from verify_hedges import close, inputs, ledger, read, require
from verify_switches import BENCH, digest, time_audit

MODEL = "position_only"
POLICIES = {MODEL, BENCH}
CONTROL = "trailing28"


def account(b):
    ledger(b)
    close(b["return_pct"], b["net"] / 1000, "Capital and net")
    require(b.get("capital", 100000) == 100000, "Starting cash")


def minute(row, limit):
    if not row["complete"]:
        require(
            row["unfinished_sleeves"] > 0 and "net" not in row and "return_pct" not in row,
            "Partial order reported as a completed book",
        )
        return
    account(row)
    require(
        0 < row["peak_share_pct"] <= limit and row["paired_fills"] >= row["parents"] > 0,
        "Paired volume or fill count",
    )
    require(0 < row["median_minutes"] <= row["max_minutes"] <= 120 * 60, "Deadline")


def participation(old):
    grid = read("participation")
    require(set(grid) == {"same_minute", "previous_minute"}, "Sizing policy")
    levels = [i / 4 for i in range(1, 21)] + [7.5, 10.0, 15.0, 20.0]
    for style, audit in grid.items():
        curve = audit["curve"]
        require(set(curve) == {str(c) for c in levels}, "Grid")
        minimum = {}
        for cap in levels:
            row = curve[str(cap)]
            require(set(row) == POLICIES, "Participation pair")
            for method, r in row.items():
                minute(r, cap)
                if r["complete"]:
                    minimum.setdefault(method, cap)
                    require(r["parents"] == old["close_01"][method]["parents"], "Parent schedule")
        require(audit["first_complete_pct"] == minimum, "Minimum tested cap")
        for case in ("late_5pct", "adverse_5pct"):
            require(set(audit[case]) == POLICIES, "Stress comparison")
            for r in audit[case].values():
                minute(r, 5.0)
        if style == "same_minute":
            for key, old_key in (("1.0", "one_pct"), ("5.0", "close_01"), ("10.0", "ten_pct")):
                for method in POLICIES:
                    require(curve[key][method] == old[old_key][method], "Original fill summary")
            for k, prior in (("adverse_5pct", "worse_prints"), ("late_5pct", "close_23")):
                require(all(audit[k][m] == old[prior][m] for m in POLICIES), "Stress record")


def diagnostics(p):
    q = read(MODEL)
    require(q["exploratory"] and len(q["starts"]) == 23, "Post-selection flag or restarts")
    tables = q["cases"]
    base = tables["base"]
    require(q["hourly_pairs"] == len(base) * 2 * 699 * 24, "Hourly accounting")
    for name, b in base.items():
        original = p["cases"]["base"][name]
        require(
            all(b[k] == original[k] for k in ("fees", "slip", "net", "volume", "switches")),
            "Linear result",
        )
        for yr in ("2025", "2026"):
            close(b["by_year_pp"][yr], p["contributions_pp"][name][yr], "Contribution")
    for row in tables.values():
        for b in row.values():
            account(b)
            close(sum(b["net_by_asset"].values()), b["net"], "Linear instruments")
            close(sum(b["by_year_pp"].values()), b["return_pct"], "Linear calendar")
    for j, key in [(0, "base"), (12, "restart")]:
        close(
            q["starts"][j]["gap_pp"],
            tables[key][MODEL]["return_pct"] - tables[key][BENCH]["return_pct"],
            "Restart",
        )
    for method, info in q["comparisons"].items():
        delta = [(r["pnl"][MODEL] - r["pnl"][method]) / 1000 for r in p["monthly"]]
        close(sum(delta), info["excess_pp"], "Net excess")
        close(sum(delta) - max(delta), info["ex_top_month_pp"], "Largest month")
        for yr, share in info["by_year_pp"].items():
            close(share, base[MODEL]["by_year_pp"][yr] - base[method]["by_year_pp"][yr], "Annual excess")
        require(
            set(info["paired_bands_pp"]) == {"28", "56", "91"}
            and all(lo <= hi for lo, hi in info["paired_bands_pp"].values()),
            "Block lengths",
        )
    for case, table in q["minute"].items():
        for b in table.values():
            minute(b, {"ten_pct": 10, "one_pct": 1}.get(case, 5))
    participation(q["minute"])


def selection(p):
    s = read("selection")
    scores = s["relative_pp"]
    require(
        len(scores) == s["models"] == 20
        and s["focus"] == MODEL
        and s["months"] == 23
        and s["benchmark"] == BENCH,
        "Model search",
    )
    require(s["best"] == max(scores, key=scores.get), "Rank")
    seen = set()
    ref = [(v["month"], v["days"], v["pnl"][BENCH]) for v in p["monthly"]]
    for study in ("delivery", "adaptive", "reference", "positioning"):
        monthly = read(study)["monthly"]
        require([(v["month"], v["days"], v["pnl"][BENCH]) for v in monthly] == ref, "Benchmark changed")
        for name in scores.keys() & monthly[0]["pnl"].keys():
            diff = sum(v["pnl"][name] - v["pnl"][BENCH] for v in monthly) / 1000
            close(diff, scores[name], "Family comparison")
            seen.add(name)
    require(seen == scores.keys(), "Missing variant")
    require(len(s["omit_one_month_pp"]) == 23, "Missing deletion")
    for v in p["monthly"]:
        close(
            s["omit_one_month_pp"][v["month"]],
            scores[MODEL] - (v["pnl"][MODEL] - v["pnl"][BENCH]) / 1000,
            "Month exclusion",
        )
    require(
        s["reps"] == 20000 and set(s["monthly_block_null"]) == {"1", "2", "3", "6"}, "Resampling grid"
    )
    for v in s["monthly_block_null"].values():
        require(
            0 < v["one_sided"] <= v["search_adjusted"] <= 1
            and 0 < v["family_max"] <= v["search_adjusted"],
            "Null proportions",
        )


def extension(p):
    extra = read("positioning_extra")
    require(
        (extra["extra_days"], extra["earlier_days"], extra["full_days"]) == (20, 699, 719),
        "Extension window",
    )
    earlier = read("delivery_extension")["strategies"]
    for method, r in extra["comparison"].items():
        for case in ("full", "restart"):
            account(r[case])
            if method in earlier:
                require(r[case] == earlier[method][case], "Extension control")
        total = r["full"]["return_pct"]
        close(total - p["cases"]["base"][method]["return_pct"], r["incremental_pp"], "Extra dates")
        close(total - p["contributions_pp"][method]["2025"], r["through_dec20_2026_pp"], "2026 total")


def transfer(p):
    q = read("positioning_transfer")
    require(q["model"] == MODEL and q["control"] == CONTROL, "Inverse comparison")
    for key, prev, count in [("btc_eth", "inverse_transfer", 2), ("other_eight", "inverse_controls", 8)]:
        part = q[key]
        original = read(prev)["cases"]
        time_audit(part["windows"], 2025, 23)
        cov = part["coverage"]
        require(
            len(cov) == count and all(v["complete"] == v["total"] for v in cov.values()),
            "Transfer coverage",
        )
        for tag in ("review_3", "review_7", "review_14"):
            require(
                sum(v[tag]["score"] for v in part["windows"]) == sum(v["total"] for v in cov.values()),
                "Projection count",
            )
            for a, b in zip(part["windows"], p["windows"], strict=True):
                require(
                    all(a[tag][k] == b[tag][k] for k in ("latest", "train")), "Different training set"
                )
        require(set(part["cases"]) == {"base", "delay", "joint", "thin"}, "Inverse grid")
        for case, v in part["cases"].items():
            b = v["complete"]
            require(set(b).isdisjoint(v["incomplete"]) and {MODEL, CONTROL} <= b.keys(), "Inverse pair")
            for tag, row in b.items():
                account(row)
                require(row["by_asset"].keys() == cov.keys(), "Inverse universe")
                close(sum(row["by_asset"].values()), row["net"], "Coin attribution")
                close(sum(row["year_pp"].values()), row["return_pct"], "Inverse calendar")
                require(
                    max(row["peak_futures_pct"], row["peak_spot_pct"]) <= (1 if case == "thin" else 5),
                    "Cap",
                )
                if tag in {CONTROL, "perpetual", "longest"}:
                    old = original[case]["complete"][tag]
                    require(
                        all(old[k] == x for k, x in row.items() if k not in ("by_asset", "year_pp")),
                        "Old control",
                    )
            close(v["excess_pp"], b[MODEL]["return_pct"] - b[CONTROL]["return_pct"], "Inverse gap")
            close(
                v["excess_2026_pp"],
                b[MODEL]["year_pp"]["2026"] - b[CONTROL]["year_pp"]["2026"],
                "Inverse 2026",
            )
            if case == "base":
                require(set(v["month_pp"]) == {r["month"] for r in p["monthly"]}, "Inverse months")
                close(sum(v["month_pp"].values()), v["excess_pp"], "Inverse monthly sum")


def turnover():
    q = read("turnover")
    hourly, fills = q["hourly"], q["previous_minute_5pct"]
    old = read(MODEL)["cases"]["base"]
    grid = read("participation")["previous_minute"]["curve"]["5.0"]
    require(
        set(hourly) == set(fills) == POLICIES | {"reduced", "monday", "monday_reduced"}, "Slower rules"
    )
    for key, book in hourly.items():
        account(book)
        minute(fills[key], 5.0)
        close(sum(book["by_year_pp"].values()), book["return_pct"], "Slow rule by year")
        if key in POLICIES:
            require(book == old[key] and fills[key] == grid[key], "Turnover anchor")
        if key == BENCH:
            continue
        v = q["relative_to_28"][key]
        saved = sum(old[BENCH][k] - book[k] for k in ("fees", "slip"))
        gross = sum(book[k] - old[BENCH][k] for k in ("basis", "funding"))
        close(v["saved_cost"], saved, "Cost difference")
        close(v["gross_gap"], gross, "Gross difference")
        close(v["net_gap_at_half_cost"], gross + 0.5 * saved, "Half cost")
        if abs(saved) > 1e-8 and 0 <= -gross / saved <= 1:
            close(v["parity_cost_fraction"], -gross / saved, "Break-even cost")
        else:
            require(v["parity_cost_fraction"] is None, "Spurious break-even")


def checks():
    p = read("positioning")
    for part, report, key, count in (
        ("development", "positioning_design", "source_digest", 2498),
        ("evaluation", "positioning", "source_digest", 1398),
        ("extra", "positioning_extra", "source_digest", 36),
        ("other", "positioning_transfer", "archive_digest", 5816),
    ):
        pins = "positioning_" + part + "_files"
        inputs(pins)
        require(
            sum(x is not None for x in read(pins).values()) == count
            and digest(pins) == read(report)[key],
            "Source registry",
        )
    diagnostics(p)
    turnover()
    selection(p)
    extension(p)
    transfer(p)
    check_figure()
    print(
        "Verified the hedge correction, 20 variants, two participation grids, December and ten inverse markets."
    )


if __name__ == "__main__":
    checks()
