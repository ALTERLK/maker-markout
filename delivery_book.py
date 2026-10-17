"""Contract-specific cash, mark and trade ledgers on a common spot path."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from carry_book import BOOK, FLOOR, Costs, drawdown
from carry_data import CLOSE, HIGH, OPEN
from delivery_model import choose
from delivery_panel import PERP, SPOT
from reconcile import reconstruct


@dataclass(frozen=True)
class Friction:
    spot: float = 10.0
    future: float = 5.0
    slip: float = 2.0
    delivery_slip: float = 5.0
    lag: int = 1

    def spread(self, k):
        return self.slip if k <= 0 else self.delivery_slip

    def fee(self, k):
        return self.spot if k == SPOT else self.future

    def one_way(self, k):
        return self.fee(k) + self.spread(k)

    def fill(self, k, delta, ref):
        if not (np.isfinite(ref) and ref > 0):
            raise ValueError("Invalid print")
        gross = abs(delta * ref)
        slip = gross * self.spread(k) * 1e-4
        fee = (gross + np.copysign(slip, delta)) * self.fee(k) * 1e-4
        return fee, slip, gross


BASE = Friction()


@dataclass
class Record:
    days: np.ndarray
    initial: float
    equity: np.ndarray
    marked: np.ndarray
    funding: np.ndarray
    basis: np.ndarray
    fees: np.ndarray
    slip: np.ndarray
    volume: np.ndarray
    dated_volume: np.ndarray
    margin: np.ndarray
    dated: np.ndarray
    changes: np.ndarray
    switches: np.ndarray
    missing: np.ndarray
    proxy: np.ndarray
    orders: list

    @property
    def daily(self):
        return np.diff(self.equity[23::24], prepend=self.initial)


def common_path(chain, days):
    """The original, always-on hedge determines spot size for every policy."""
    orders = []
    ref, _ = reconstruct(chain.d, days, np.ones(len(days)), (0.5, 0.5), Costs(), orders=orders)
    if not orders or orders[-1][0] != 24 * days[-1] + 23:
        raise ValueError("Incomplete reference schedule")
    moves = np.zeros(len(days), dtype=np.int64)
    for h, q in orders[:-1]:
        if h % 24 != 1 or abs(q * 1000 - round(q * 1000)) > 1e-7:
            raise ArithmeticError("Unmatched lot or clock")
        moves[h // 24 - days[0]] = round(q * 1000)
    return np.cumsum(moves) * 0.001, ref


def trades(q, old, newq, new):
    """Positive means buy. Net only within an identical instrument."""
    legs = {}
    if newq != q:
        legs[SPOT] = newq - q
    if q:
        legs[old] = q
    if newq:
        legs[new] = legs.get(new, 0.0) - newq
    orders = {k: v for k, v in legs.items() if abs(v) > 1e-10}
    if abs(sum(orders.values())) > 1e-9:
        raise ArithmeticError("Unmatched base units")
    return orders


def run(chain, days, targets, rules, friction=BASE, *, initial=BOOK / 2):
    n = len(days)
    if not n or len(targets) != n or len(rules) != n or np.any(np.diff(days) != 1):
        raise ValueError("Misaligned inputs")
    if days[0] < 1 or days[-1] >= chain.d.n or np.any(targets < 0) or not np.isfinite(targets).all():
        raise ValueError("Invalid schedule")
    if (
        not 0 < friction.lag < 8
        or min(friction.spot, friction.future, friction.slip, friction.delivery_slip) < 0
    ):
        raise ValueError("Invalid execution scenario")
    equity = np.empty(n * 24)
    marked = np.empty_like(equity)
    rows = np.zeros((11, n))
    funding, basis, fees, slip, volume, dated_vol, dated, changes, switches, missing, proxy = rows
    margin = np.full(n, np.inf)
    d, legs = chain.d, chain.legs
    log = []
    q = 0.0
    old = None
    nav = initial
    for i, (day, target, rule) in enumerate(zip(days, targets, rules, strict=True)):
        day = int(day)
        request = choose(chain, day, old, rule, BASE.one_way)
        for k in range(24):
            h = 24 * day + k
            step = 24 * i + k
            if q and old and h >= old * 24 + 8:
                raise ArithmeticError("Expired position")
            credit = q * d.cashflow[h] if old == PERP else 0.0
            nav += credit
            funding[i] += credit
            movement = 0.0
            if q:
                leg = legs[old]
                prem0 = leg.bars[h - 1, CLOSE] - d.spot[h - 1, CLOSE]
                prem1 = leg.bars[h, CLOSE] - d.spot[h, CLOSE]
                movement = q * (prem0 - prem1)
                high = leg.marks[h, HIGH]
                free = nav - q * d.spot[h - 1, CLOSE] - q * (high - leg.bars[h - 1, CLOSE])
                margin[i] = min(margin[i], free / (q * high))
            terminal = step + 1 == len(equity)
            if k == friction.lag or terminal:
                newq, new = (0.0, None) if terminal else (target, request if target else None)
                order = trades(q, old, newq, new)
                if order and not all(legs[c].liquid[h] for c in order):
                    if terminal:
                        raise ValueError("Terminal price unavailable")
                    missing[i] += 1
                elif order:
                    changes[i] += 1
                    switches[i] += int(q > 0 and newq > 0 and old != new)
                    log.append((h, order))
                    for c, amt in order.items():
                        ref = legs[c].bars[h, OPEN]
                        fee, cost, value = friction.fill(c, amt, ref)
                        volume[i] += value
                        if c > 0:
                            dated_vol[i] += value
                        fees[i] += fee
                        slip[i] += cost
                        nav -= fee + cost
                        movement += amt * (legs[c].bars[h, CLOSE] - ref)
                    q, old = newq, new
            nav += movement
            basis[i] += movement
            equity[step] = marked[step] = nav
            if q:
                leg = legs[old]
                dated[i] += int(old > 0)
                proxy[i] += int(leg.proxy[h])
                marked[step] += q * (leg.bars[h, CLOSE] - leg.marks[h, CLOSE])
                high = leg.marks[h, HIGH]
                free = nav - q * d.spot[h, CLOSE] - q * (high - leg.bars[h, CLOSE])
                margin[i] = min(margin[i], free / (q * high))
                if not np.isfinite(marked[step]):
                    raise ArithmeticError("Unavailable valuation")
            if margin[i] < FLOOR:
                raise ArithmeticError("Collateral below floor")
    if q or not np.isfinite(equity).all():
        raise ArithmeticError("Unsettled inventory")
    out = Record(
        days,
        initial,
        equity,
        marked,
        funding,
        basis,
        fees,
        slip,
        volume,
        dated_vol,
        margin,
        dated,
        changes,
        switches,
        missing,
        proxy,
        log,
    )
    np.testing.assert_allclose(out.daily, funding + basis - fees - slip, atol=1e-6, rtol=0)
    return out


def combine(books):
    days = books[0].days
    if any(not np.array_equal(x.days, days) for x in books):
        raise ValueError("Different dates")
    sums = {
        k: sum(getattr(x, k) for x in books)
        for k in Record.__dataclass_fields__
        if k not in ("days", "margin", "orders", "dated")
    }
    return Record(
        days=days,
        margin=np.minimum.reduce([x.margin for x in books]),
        dated=np.mean([x.dated for x in books], axis=0),
        orders=[],
        **sums,
    )


def report(b):
    net = b.equity[-1] - b.initial
    lo = b.margin.min()

    def rounded(x):
        return round(float(x), 6)

    return dict(
        capital=b.initial,
        net=rounded(net),
        return_pct=rounded(net * 100 / b.initial),
        trade_dd_pct=rounded(drawdown(b.equity, b.initial)),
        mark_dd_pct=rounded(drawdown(b.marked, b.initial)),
        min_margin_ratio=None if not np.isfinite(lo) else rounded(lo),
        worst_day=rounded(b.daily.min()),
        dated_pct=rounded(b.dated.mean() * 100 / 24),
        **{
            k: rounded(getattr(b, k).sum())
            for k in ("funding", "basis", "fees", "slip", "volume", "dated_volume")
        },
        **{k: int(getattr(b, k).sum()) for k in ("changes", "switches", "missing", "proxy")},
    )


def run_all(chains, scores, methods, friction=BASE):
    shared = [common_path(chain, scores.days) for chain in chains]
    result = {}
    for method in methods:
        blocks = []
        for idx, (chain, (target, ref)) in enumerate(zip(chains, shared, strict=True)):
            rules = (
                scores.values[method][idx] if method in scores.values else [method] * len(scores.days)
            )
            b = run(chain, scores.days, target, rules, friction)
            if method == "perpetual" and friction == BASE:
                np.testing.assert_allclose(b.equity, ref, atol=1e-6, rtol=0)
            blocks.append(b)
        result[method] = (combine(blocks), blocks)
    return result
