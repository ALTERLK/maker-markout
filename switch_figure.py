"""Render the monthly excess curve and its cost attribution directly from the published records."""

import argparse
import json
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SVG = ROOT / "docs" / "switches.svg"
NAVY = "#142e40"
GREY = "#4a6071"
TEAL = "#006960"
AMBER = "#a54625"
LINE = "#d2dfe3"


def chart():
    data = json.loads((ROOT / "evidence" / "positioning.json").read_text(encoding="utf8"))
    picked = "position_only"
    control = "average_trailing28"
    b = data["cases"]["base"]
    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1040 484" width="1040" height="484" role="img" aria-labelledby="title desc">',
        '<title id="title">The five-input correction saved more on trading than it lost on gross carry</title>',
        '<desc id="desc">Monthly P&amp;L relative to the 28-day funding rule on the same BTC and ETH inventory. The May 2025 gain mostly reversed in June. This was an exploratory result.</desc>',
        '<rect width="1040" height="484" fill="#fff"/>',
        '<g font-family="Segoe UI, Arial, sans-serif">',
    ]

    def text(x, y, s, size=16, color=NAVY, bold=False, anchor="start"):
        weight = 700 if bold else 400
        lines.append(
            f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" font-weight="{weight}" font-size="{size}" fill="{color}">{escape(s)}</text>'
        )

    def line(x, y, a, b, stroke=LINE, width=1):
        lines.append(
            f'<path d="M{x:.1f} {y:.1f} L{a:.1f} {b:.1f}" fill="none" stroke="{stroke}" stroke-width="{width}"/>'
        )

    text(32, 36, "BTC AND ETH     /     JAN 2025 TO NOV 2026", 15, TEAL, True)
    text(1007, 36, "100,000 USDT   ·   SIMULATED", 15, GREY, True, "end")
    line(32, 51, 1008, 51, TEAL, 2)
    text(32, 89, "Lower turnover paid for the narrow lead", 29, NAVY, True)
    text(
        32,
        119,
        "Five-input correction minus the 28-day funding rule, after fees, slippage and liquidation",
        18,
        GREY,
    )
    text(32, 162, "Cumulative difference at month end", 18, NAVY, True)
    text(634, 162, "USDT", 15, GREY, True, "end")
    text(694, 162, "P&L contribution", 18, NAVY, True)
    text(1007, 162, "USDT", 15, GREY, True, "end")

    def x(i):
        return 84 + i * 23.3

    def y(v):
        return 331 - v * 0.45

    for v in range(-100, 301, 100):
        text(69, y(v) + 5, str(v), 15, GREY, False, "end")
        line(83, y(v), 635, y(v), GREY if not v else LINE, 1.25 if not v else 1)
    line(x(12), y(300), x(12), y(-100), LINE)
    for a, s in [
        (0, "Start"),
        (5, "May 25"),
        (9, "Sep 25"),
        (12, "Dec 25"),
        (16, "Apr 26"),
        (20, "Aug 26"),
        (23, "Nov 26"),
    ]:
        text(x(a), 400, s, 14, GREY, False, "middle")
    v = 0.0
    for i, r in enumerate(data["monthly"], 1):
        p = r["pnl"]
        nv = v + p[picked] - p[control]
        line(x(i - 1), y(v), x(i), y(nv), TEAL, 3.5)
        lines.append(f'<circle cx="{x(i):.1f}" cy="{y(nv):.1f}" r="3.7" fill="{TEAL}"/>')
        if i in (5, 12, 23):
            text(
                x(i) - 6,
                y(nv) - {5: 21, 12: 13, 23: 26}[i],
                f"{nv:+.0f}",
                16,
                TEAL,
                True,
                "end" if i != 12 else "middle",
            )
        v = nv
    line(662, 151, 662, 400, LINE)
    pos = 199
    for i, (title, col, sign) in enumerate(
        [
            ("Basis change", "basis", 1),
            ("Funding", "funding", 1),
            ("Fees saved", "fees", -1),
            ("Slippage saved", "slip", -1),
            ("Net difference", "net", 1),
        ]
    ):
        val = sign * (b[picked][col] - b[control][col])
        if i == 4:
            line(694, pos - 30, 1008, pos - 30, NAVY, 1.6)
        color = TEAL if val >= 0 else AMBER
        text(694, pos, title, 17, NAVY, i == 4)
        text(1007, pos, f"{val:+,.2f}", 18, color, True, "end")
        if i < 3:
            line(694, pos + 12, 1008, pos + 12, LINE, 0.9)
        pos += 45
    line(32, 420, 1008, 420, LINE)
    text(
        32,
        446,
        "Exploratory comparison. The primary model lagged the rule. Removing May 2025 erased the smaller model’s lead.",
        16,
        GREY,
    )
    text(
        32,
        469,
        "Monthly walk-forward fits. Each strategy held the same spot quantities and paid for every hedge change.",
        15,
        GREY,
    )
    if abs(v - (b[picked]["net"] - b[control]["net"])) > 1e-4:
        raise ValueError("Attribution mismatch")
    return "\n".join(lines + ["</g></svg>", ""])


def check():
    if SVG.read_text(encoding="utf8") != chart():
        raise ValueError("Stale switch figure")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    if p.parse_args().check:
        check()
    else:
        SVG.write_text(chart(), encoding="utf8", newline="\n")
