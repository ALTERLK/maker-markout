"""Draw the research figures directly from the aggregate JSON, without plotting dependencies."""

from __future__ import annotations

import argparse
from datetime import date
from html import escape
from statistics import mean

from verify import EVIDENCE, read

INK, SUB, TEAL, SLATE, RULE, GOLD = "#112D44", "#445E73", "#007969", "#537693", "#DDE6EA", "#AD501E"


class Plot:
    def __init__(self, title, height):
        self.items = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="{height}" viewBox="0 0 1200 {height}" role="img">',
            f"<title>{escape(title)}</title>",
            '<rect width="100%" height="100%" fill="#ffffff"/>',
            '<g font-family="Arial, Helvetica, sans-serif" font-variant-numeric="tabular-nums">',
        ]

    def text(self, x, y, label, size=18, fill=SUB, anchor="start", bold=False):
        weight = "700" if bold else "400"
        self.items.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" fill="{fill}" '
            f'text-anchor="{anchor}" font-weight="{weight}">{escape(str(label))}</text>'
        )

    def line(self, x, y, xx, yy, color=RULE, width=1.5):
        self.items.append(
            f'<line x1="{x:.2f}" y1="{y:.2f}" x2="{xx:.2f}" y2="{yy:.2f}" '
            f'stroke="{color}" stroke-width="{width}"/>'
        )

    def dot(self, x, y, r, fill, stroke="none"):
        self.items.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{fill}" stroke="{stroke}" stroke-width="3"/>'
        )

    def finish(self):
        return "\n".join(self.items + ["</g>", "</svg>", ""])


def tails():
    study = read(EVIDENCE, "risk")["exploratory"]
    fig = Plot("Five-second losses of at least five basis points, conditional on a simulated fill", 474)
    fig.text(30, 42, "Which fills face the largest losses?", 27, INK, bold=True)
    fig.text(30, 75, "Observed event rate by predicted risk decile", 20)
    fig.text(624, 42, "Does the model beat volatility alone?", 27, INK, bold=True)
    fig.text(624, 75, "Mean venue-day ROC AUC, by test window", 20)
    fig.line(593, 24, 593, 421)
    for pct in (0, 5, 10, 15):
        y = 346 - pct * 15
        fig.text(78, y + 6, f"{pct}%", 18, SUB, "end")
        fig.line(88, y, 561, y)
    for j, row in enumerate(study["deciles"]):
        x, rate = 113 + j * 47, row["observed"]
        y = 346 - 1500 * rate
        fig.line(x, 346, x, y, TEAL if j in (0, 9) else "#79B6AD", 31)
        fig.text(x, 374, j + 1, 18, SUB, "middle")
        if j in (0, 9):
            fig.text(x, y - 12 if j == 0 else 109, f"{rate:.2%}", 19, INK, "middle", True)
    fig.text(90, 411, "Lowest risk", 18, TEAL, bold=True)
    fig.text(562, 411, "Highest risk", 18, TEAL, "end", True)

    def position(auc):
        return 805 + (auc - 0.62) * 1940

    for ref in (0.62, 0.66, 0.70, 0.74, 0.78):
        x = position(ref)
        fig.line(x, 104, x, 346)
        fig.text(x, 374, f"{ref:.2f}", 18, SUB, "middle")
    for i in range(6):
        group = study["venue_days"][8 * i : 8 * (i + 1)]
        d0, d1 = (date.fromisoformat(group[n]["day"]) for n in (0, -1))
        span = d0.strftime("%b ’%y") + " – " + d1.strftime("%b ’%y")
        a, b = [mean(r["metrics"][m]["auc"] for r in group) for m in ("volatility", "full")]
        y = 124 + i * 41
        fig.text(624, y + 6, span, 18)
        fig.line(position(a), y, position(b), y, "#9BBDBF", 4)
        fig.dot(position(a), y, 6, "#fff", SLATE)
        fig.dot(position(b), y, 7, TEAL)
        fig.text(1172, y + 6, f"{b:.3f}", 18, INK, "end", True)
    fig.dot(721, 405, 6, "#fff", SLATE)
    fig.text(738, 411, "Volatility control", 18)
    fig.dot(941, 405, 7, TEAL)
    fig.text(958, 411, "Two-venue model", 18, TEAL, bold=True)
    fig.line(30, 434, 1170, 434)
    fig.text(
        30,
        461,
        f"BTCUSDT perpetuals   /   24 test dates   /   {study['fills']:,} simulated fills   /   "
        f"{study['events']:,} losses of 5 bp or more after five seconds",
        17,
    )
    return fig.finish()


def economics():
    s = read(EVIDENCE, "summary")["scenarios"]
    fig = Plot("Quote filtering, matched adverse-fill rates and inventory-adjusted economics", 409)
    fig.text(30, 42, "Fewer adverse fills, little change in net P&L per unit traded", 28, INK, bold=True)
    fig.text(
        30,
        80,
        "Adverse means a loss of at least 1 bp at five seconds. Net results include a 1 bp maker fee.",
        19,
    )
    fig.line(30, 105, 1170, 105)
    fig.text(30, 139, "Execution rule", 19, INK, bold=True)
    fig.text(310, 139, "Matched reduction (pp)", 19, INK, bold=True)
    fig.text(712, 139, "Passive (bp)", 19, INK, bold=True)
    fig.text(938, 139, "Filtered (bp)", 19, INK, bold=True)
    for i, pair in enumerate(
        (
            ("base", "100 ms · through"),
            ("fast", "25 ms · through"),
            ("slow", "250 ms · through"),
            ("queue", "100 ms · queue"),
        )
    ):
        key, title = pair
        left, right = s[key]["all"], s[key]["full"]
        reduction = 100 * (right["matched_rate"] - right["bad_rate"])
        y = 180 + i * 48
        fig.line(30, y + 22, 1170, y + 22)
        fig.text(30, y + 6, title, 20, INK)
        fig.line(310, y, 310 + reduction * 250, y, TEAL, 13)
        fig.text(580, y + 6, f"{reduction:.3f}", 20, TEAL, bold=True)
        fig.text(770, y + 6, f"{left['net_per_turnover_bp']:.3f}", 20, SUB, "middle")
        fig.text(1000, y + 6, f"{right['net_per_turnover_bp']:.3f}", 20, GOLD, "middle", True)
    fig.text(
        30,
        386,
        "The matched control fixes labelled fill counts within venue, date, UTC hour and side. P&L includes the inventory cap.",
        17,
    )
    return fig.finish()


def carry_curve():
    data = read(EVIDENCE, "carry")
    monthly = data["monthly"]
    capital = data["aggregate"]["capital"]
    fig = Plot("Matched spot and perpetual positions. Net return after costs versus controls.", 488)
    fig.text(30, 40, "The hedge earned funding. Trading less kept more of it.", 26, INK, bold=True)
    fig.text(30, 75, "Cumulative return at month end, % of the full 100,000 USDT account", 18)
    fig.text(804, 75, "Net return under stress", 18, INK, bold=True)

    def x(i):
        return 75 + 535 * i / len(monthly)

    def y(pct):
        return 384 - 120 * pct

    for pct in (0, 0.5, 1.0, 1.5, 2.0):
        fig.text(60, y(pct) + 6, f"{pct:.1f}", 16, SUB, "end")
        fig.line(x(0), y(pct), x(23), y(pct), SLATE if pct == 0 else RULE)
    for i, month in ((0, "Start"), (6, "Jun 2025"), (12, "Dec"), (18, "Jun 2026"), (23, "Nov")):
        fig.text(x(i), 414, month, 16, SUB, "middle")
    for col, key, title in (
        (SLATE, "always", "Passive"),
        (GOLD, "carry_28", "Trailing"),
        (TEAL, "net", "Ridge"),
    ):
        total = 0.0
        for i, row in enumerate(monthly, 1):
            change = 100 * row[key] / capital
            fig.line(x(i - 1), y(total), x(i), y(total + change), col, 4 if key == "net" else 2.5)
            total += change
        fig.dot(x(len(monthly)), y(total), 5, col)
        fig.text(626, y(total) + 6, title, 17, col, bold=True)
        fig.text(771, y(total) + 6, f"{total:.2f}%", 17, col, "end", True)
    fig.line(790, 90, 790, 423)
    for i, (key, label) in enumerate(
        (
            ("base", "Base, 2 bp per leg"),
            ("both_legs_5bp", "5 bp per leg"),
            ("both_legs_10bp", "10 bp per leg"),
            ("double_fees", "Double fees"),
            ("one_hour_later", "One hour later"),
            ("half_positive_receipts", "Half positive funding"),
            ("joint", "Combined stress"),
        )
    ):
        row = 122 + 44 * i
        value = data["stress"][key]["ml"]["return_pct"]
        fig.text(807, row, label, 17, INK)
        fig.text(1167, row, f"{value:+.2f}%", 18, TEAL if value > 0.1 else GOLD, "end", True)
        fig.line(807, row + 14, 1167, row + 14)
    fig.text(
        30,
        463,
        "Jan 2025 to Nov 2026 UTC. Combined stress uses 5 bp slippage on each leg, a one-hour delay and half the positive funding.",
        17,
    )
    return fig.finish()


def delivery_curve():
    d = read(EVIDENCE, "delivery")
    key = d["selected"]
    rows = d["monthly"]
    fig = Plot(
        "The choice of hedge mattered in the first four months. Later gains tracked the perpetual.", 536
    )
    fig.text(32, 43, "The lead came from the first two quarterly hedges", 28, INK, bold=True)
    fig.text(32, 78, "Month-end net return on 100,000 USDT", 18)
    fig.text(839, 78, "What changed, in USDT", 18, INK, bold=True)

    def x(i):
        return 73 + 553 * i / len(rows)

    def y(v):
        return 417 - 76 * v

    fig.items.append(f'<rect x="73" y="111" width="{x(4) - 73:.2f}" height="306" fill="#EAF5F1"/>')
    for v in range(5):
        fig.text(59, y(v) + 6, f"{v}%", 16, SUB, "end")
        fig.line(x(0), y(v), x(23), y(v), SLATE if v == 0 else RULE)
    for i, title in (
        (0, "Start"),
        (4, "Apr 2025"),
        (8, "Aug"),
        (12, "Dec"),
        (16, "Apr 2026"),
        (20, "Aug"),
        (23, "Nov"),
    ):
        fig.text(x(i), 445, title, 16, SUB, "middle")
    for name, label, stroke, dy in (
        ("perpetual", "Perpetual", SLATE, 0),
        ("longest", "Longest", GOLD, -11),
        (key, "Model", TEAL, 8),
    ):
        val = 0.0
        for i, m in enumerate(rows, 1):
            new = val + m["pnl"][name] / 1000
            fig.line(x(i - 1), y(val), x(i), y(new), stroke, 4.6 if name == key else 2.6)
            val = new
        fig.dot(x(len(rows)), y(val), 4.8, stroke)
        fig.text(642, y(val) + 6 + dy, label, 17, stroke, bold=True)
        fig.text(798, y(val) + 6 + dy, f"{val:.2f}%", 17, stroke, "end", True)
    fig.line(818, 92, 818, 449)
    a, b = d["summary"][key], d["summary"]["perpetual"]
    for j, (k, title, sign) in enumerate(
        (
            ("basis", "Basis P&L", 1),
            ("funding", "Funding", 1),
            ("fees", "Fees", -1),
            ("slip", "Slippage", -1),
            ("net", "Net difference", 1),
        )
    ):
        v = sign * (a[k] - b[k])
        row = 140 + 49 * j
        fig.text(840, row, title, 18, INK, bold=k == "net")
        fig.text(1168, row, f"{v:+,.2f}", 19, TEAL if v >= 0 else GOLD, "end", True)
        fig.line(840, row + 15, 1168, row + 15)
    fig.text(840, 397, "BTC and ETH each switched once.", 17, SUB)
    fig.text(840, 424, "Neither added to the lead in 2026.", 17, SUB)
    fig.line(32, 470, 1168, 470)
    fig.text(
        32,
        504,
        "1 Jan 2025 to 30 Nov 2026. The longest-tenor rule rolls at each new eligible listing. Shading marks the opening four months.",
        17,
    )
    return fig.finish()


def transfer_figure():
    src = read(EVIDENCE, "inverse_controls")["cases"]["base"]["complete"]
    dst = read(EVIDENCE, "inverse_transfer")["cases"]["base"]["complete"]
    fig = Plot("Net returns in two separate inverse books on the same dates", 488)
    fig.text(32, 44, "The cash rule lost ground in the eight-asset test", 27, INK, bold=True)
    fig.text(32, 78, "Cumulative net return on separate 100,000 USDT accounts, Jan 2025 to Nov 2026", 18)
    for x, title in ((284, "Eight source assets"), (756, "BTC and ETH held out")):
        fig.text(x, 129, title, 20, INK, bold=True)
        for j in range(5):
            fig.line(x + 81 * j, 151, x + 81 * j, 390)
            fig.text(x + 81 * j, 418, f"{j}%", 16, SUB, "middle")
    for i, (key, title) in enumerate(
        (
            ("perpetual", "Passive perpetual"),
            ("reserve/anchored", "Cash rule"),
            ("unanchored", "Direct ridge"),
            ("anchored", "Anchored ridge"),
            ("trailing28", "28-day funding"),
            ("longest", "Longest tenor"),
        )
    ):
        y = 171 + 41 * i
        fig.text(32, y + 6, title, 18, INK, bold=key in ("reserve/anchored", "unanchored"))
        for j, (x, books) in enumerate(((284, src), (756, dst))):
            v = books[key]["return_pct"]
            chosen = key == ("reserve/anchored" if j == 0 else "unanchored")
            hue = TEAL if chosen else SLATE if key == "perpetual" else "#93AEBB"
            fig.items.append(
                f'<rect x="{x}" y="{y - 9}" width="{v * 81:.2f}" height="18" fill="{hue}"/>'
            )
            fig.text(x + v * 81 + 9, y + 6, f"{v:.2f}%", 17, TEAL if chosen else INK, bold=chosen)
    fig.line(32, 438, 1168, 438)
    fig.text(
        32,
        468,
        "Teal marks the rule fixed for each test. No BTC or ETH inverse outcomes entered the two fitted models.",
        17,
        SUB,
    )
    return fig.finish()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    options = parser.parse_args()
    for name, content in (
        ("tail-risk", tails()),
        ("execution", economics()),
        ("carry", carry_curve()),
        ("delivery", delivery_curve()),
        ("inverse", transfer_figure()),
    ):
        path = EVIDENCE.parent / "docs" / (name + ".svg")
        if options.check:
            if path.read_text(encoding="utf8") != content:
                raise SystemExit(f"Outdated figure {path.name}")
        else:
            path.write_text(content, encoding="utf8", newline="\n")
