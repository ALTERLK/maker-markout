"""Daily decisions with hourly funding, collateral and matched-unit accounting."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from carry_data import CLOSE, HIGH, OPEN, calendar

BOOK = 100_000.0
TARGET = 0.30
BAND = (0.20, 0.40)
STEP = 0.001
FLOOR = 0.10


@dataclass(frozen=True)
class Costs:
    spot_bp: float = 10
    perp_bp: float = 5
    slip_bp: float = 2
    delay: int = 1
    receipt: float = 1.0


def execution(delta, spot, perp, costs):
    """Spot and perp cross in opposite directions. Pay fees on adverse fill values."""
    if not delta:
        return 0.0, 0.0, 0.0
    adverse = np.copysign(costs.slip_bp * 1e-4, delta)
    gross = abs(delta) * (spot + perp)
    fee = (
        abs(delta) * (spot * (1 + adverse) * costs.spot_bp + perp * (1 - adverse) * costs.perp_bp) * 1e-4
    )
    return float(fee), gross * abs(adverse), gross


def direction(old, score, entry, exit_):
    return score >= exit_ if old else score >= entry


@dataclass
class Ledger:
    initial: float
    days: np.ndarray
    nav: np.ndarray
    hourly: np.ndarray
    funding: np.ndarray
    basis: np.ndarray
    fees: np.ndarray
    slip: np.ndarray
    volume: np.ndarray
    opens: np.ndarray
    closes: np.ndarray
    resizes: np.ndarray
    nocross: np.ndarray
    held: np.ndarray
    proxies: np.ndarray
    margin: np.ndarray
    signal: np.ndarray

    def changes(self):
        return np.diff(self.nav, prepend=self.initial)


def run_asset(d, days, forecasts, gate, costs=Costs(), *, initial=BOOK / 2):
    """Use an exclusive cutoff at 00 UTC. Rebalance after that hour's settlement."""
    if not len(days) or len(days) != len(forecasts) or not np.isfinite(forecasts).all():
        raise ValueError("Incomplete forecasts")
    if not (np.diff(days) == 1).all() or days[0] < 1 or days[-1] >= d.n:
        raise ValueError("Calendar gap")
    if not 0 < costs.delay < 8:
        raise ValueError("Execution cannot span a settlement")
    if any(x < 0 for x in (costs.spot_bp, costs.perp_bp, costs.slip_bp, costs.receipt)):
        raise ValueError("Invalid costs or delay")
    n = len(days)
    daily = np.zeros((12, n))
    funding, basis, fee, slip, volume, opens, closes, resizes, missing, held, proxies, signal = daily
    nav = np.empty(n)
    hourly = np.empty((n, 24))
    margin = np.full(n, np.inf)
    q = 0.0
    equity = initial
    s, p, m = d.spot, d.perp, d.mark
    spread = p[:, CLOSE] - s[:, CLOSE]
    # From the prior hour's close to this hour's close. Settlement comes first.
    close_delta = np.r_[0.0, -np.diff(spread)]
    credits = d.cashflow.copy()
    credits[credits > 0] *= costs.receipt
    entry, exit_ = gate
    for j, (day, f) in enumerate(zip(days, forecasts, strict=True)):
        h = int(day) * 24
        requested = direction(q > 0, f, entry, exit_)
        signal[j] = requested
        price = s[h - 1, CLOSE]
        ratio = q * price / equity
        target = q
        if not requested:
            target = 0.0
        elif not BAND[0] <= ratio <= BAND[1]:
            target = np.floor(TARGET * equity / price / STEP) * STEP
        # Only prices from the prior completed bar enter the order quantity.
        for k in range(24):
            t = h + k
            equity += q * credits[t]
            funding[j] += q * credits[t]
            if q and t % 8 == 0 and d.proxy[t]:
                proxies[j] += 1
            change = q * close_delta[t]
            if q:
                before = equity - q * s[t - 1, CLOSE] - q * (m[t, OPEN] - p[t - 1, CLOSE])
                margin[j] = min(margin[j], before / (q * m[t, OPEN]))
                if margin[j] < FLOOR:
                    raise ArithmeticError(f"Opening collateral constraint on {calendar(day)}")
            terminal = j == n - 1 and k == 23
            if k == costs.delay or terminal:
                delta = (0.0 if terminal else target) - q
                if delta and not d.available[t]:
                    if terminal:
                        raise ValueError("No valid terminal execution")
                    missing[j] += 1
                elif delta:
                    a, b = s[t, OPEN], p[t, OPEN]
                    fees, friction, turnover = execution(delta, a, b, costs)
                    fee[j] += fees
                    slip[j] += friction
                    volume[j] += turnover
                    equity -= fees + friction
                    new = q + delta
                    if q == 0:
                        opens[j] += 1
                    elif not new:
                        closes[j] += 1
                    else:
                        resizes[j] += 1
                    change += delta * (s[t, CLOSE] - a + b - p[t, CLOSE])
                    q = new
            equity += change
            basis[j] += change
            hourly[j, k] = equity
            if q:
                held[j] += 1
                high = m[t, HIGH]
                collateral = equity - q * s[t, CLOSE] - q * (high - p[t, CLOSE])
                margin[j] = min(margin[j], collateral / (q * high))
                if collateral < q * high * FLOOR:
                    raise ArithmeticError(f"Collateral constraint on {calendar(day)}")
        nav[j] = equity
    if q != 0:
        raise ArithmeticError("Residual inventory")
    result = Ledger(
        initial,
        days,
        nav,
        hourly,
        funding,
        basis,
        fee,
        slip,
        volume,
        opens,
        closes,
        resizes,
        missing,
        held,
        proxies,
        margin,
        signal,
    )
    np.testing.assert_allclose(result.changes(), funding + basis - fee - slip, atol=1e-7, rtol=1e-9)
    return result


def combine_books(books):
    days = books[0].days
    if not all(np.array_equal(b.days, days) for b in books):
        raise ValueError("Misaligned sleeves")
    sums = {
        k: sum(getattr(b, k) for b in books)
        for k in Ledger.__dataclass_fields__
        if k not in ("days", "margin", "signal", "held")
    }
    return Ledger(
        days=days,
        margin=np.minimum.reduce([b.margin for b in books]),
        signal=np.mean([b.signal for b in books], axis=0),
        held=np.mean([b.held for b in books], axis=0),
        **sums,
    )


def drawdown(path, capital):
    v = np.r_[capital, np.ravel(path)]
    return float(100 * (1 - v / np.maximum.accumulate(v)).max())


def stats(b):
    net = b.nav[-1] - b.initial
    lo = b.margin.min()
    return dict(
        capital=b.initial,
        net=round(float(net), 6),
        return_pct=round(float(100 * net / b.initial), 6),
        hourly_dd_pct=round(drawdown(b.hourly, b.initial), 6),
        daily_dd_pct=round(drawdown(b.nav, b.initial), 6),
        hours_active_pct=round(float(b.held.mean() / 24 * 100), 4),
        min_margin_ratio=None if not np.isfinite(lo) else round(float(lo), 6),
        worst_day=round(float(b.changes().min()), 6),
        **{
            k: round(float(getattr(b, k).sum()), 6)
            for k in ("funding", "basis", "fees", "slip", "volume")
        },
        **{k: int(getattr(b, k).sum()) for k in ("opens", "closes", "resizes", "nocross", "proxies")},
    )
