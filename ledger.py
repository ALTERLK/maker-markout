"""Finite inventory and quote-currency cash accounting on the decision grid."""

from __future__ import annotations

import numpy as np

from features import LOT_BTC

CAP = 5
MAKER_BP = 1.0
EXIT_BP = 5.0
ADVERSE_BP = 1.0


def allowed_fills(selected, potential, cap):
    """Reserve capacity from position at submission. Do not use an opposite fill in advance."""
    if cap <= 0 or int(cap) != cap:
        raise ValueError("Positive integral position limit required")
    bid, ask = (selected & potential).T
    position = 0
    for i in np.flatnonzero(bid | ask):
        if position == cap:
            bid[i] = False
        if position == -cap:
            ask[i] = False
        position += int(bid[i]) - int(ask[i])
    return np.column_stack((bid, ask))


def ledger(
    limit, potential, selected, mid, close, funding, *, cap=CAP, maker_bp=MAKER_BP, close_bp=EXIT_BP
):
    """A positive position is long BTC. Funding is USDT per BTC at the period boundary."""
    n = len(limit)
    if (
        limit.shape != (n, 2)
        or potential.shape != limit.shape
        or selected.shape != limit.shape
        or mid.shape != (n,)
        or funding.shape != (n,)
        or n == 0
    ):
        raise ValueError("Inconsistent ledger arrays")
    if (
        not np.isfinite(close).all()
        or not 0 < close[0] < close[1]
        or np.any(mid <= 0)
        or not np.isfinite(mid).all()
        or not np.isfinite(funding).all()
    ):
        raise ValueError("Cannot mark inventory")
    if np.any(selected & (limit <= 0)):
        raise ValueError("Selected side has no valid submission price")
    done = allowed_fills(selected, potential, cap)
    lots = done[:, 0].astype(np.int64) - done[:, 1]
    inventory = np.r_[0, np.cumsum(lots)]
    if np.max(np.abs(inventory)) > cap:
        raise ValueError("Limit breach")
    inv_before = inventory[:-1]
    blocked = int(
        np.sum(selected[:, 0] & (inv_before == cap)) + np.sum(selected[:, 1] & (inv_before == -cap))
    )
    pos = LOT_BTC * inventory
    used = done * (limit * LOT_BTC)
    trade_cash = used[:, 1] - used[:, 0]
    turnover = used[:, 0] + used[:, 1]
    charges = turnover * (maker_bp / 10_000)
    funding_cash = -funding * pos[:-1]
    residual = float(pos[-1])
    close_mid = float(np.mean(close))
    exit_price = float(close[0] if residual > 0 else close[1])
    close_cost = residual * (close_mid - exit_price)
    closing_fee = abs(residual) * exit_price * close_bp / 10_000
    gross = float(trade_cash.sum() + residual * close_mid)
    fees = float(charges.sum())
    carry = float(funding_cash.sum())
    net = gross - fees + carry - close_cost - closing_fee
    cash = np.r_[0.0, np.cumsum(trade_cash - charges + funding_cash)]
    equity = np.r_[cash[:-1] + pos[:-1] * mid, cash[-1] + residual * close_mid, net]
    if not np.isclose(net, cash[-1] + residual * exit_price - closing_fee, atol=1e-7, rtol=1e-10):
        raise ValueError("Cash-flow identity failed")
    dd = float((np.maximum.accumulate(equity) - equity).max())
    volume = float(turnover.sum())
    return {
        "requested": int(selected.sum()),
        "blocked": blocked,
        "submitted": int(selected.sum()) - blocked,
        "executions": int(done.sum()),
        "turnover_usdt": volume,
        "gross_usdt": gross,
        "maker_fee_usdt": fees,
        "funding_usdt": carry,
        "terminal_spread_usdt": close_cost,
        "terminal_fee_usdt": closing_fee,
        "net_usdt": float(net),
        "max_drawdown_usdt": dd,
        "peak_lots": int(np.abs(inventory).max()),
        "inventory_abs_sum": int(np.abs(inv_before).sum()),
        "inventory_ticks": n,
        "at_limit_ticks": int((np.abs(inv_before) == cap).sum()),
        "liquidated_lots": int(inventory[-1]),
    }, done


def expected_bad_by_bucket(marks, selected, bucket):
    """Expected toxic count for an ex-post, count-matched draw from each hour and side."""
    if marks.shape != selected.shape or len(bucket) != len(marks):
        raise ValueError("Inconsistent matching arrays")
    valid = np.isfinite(marks)
    taken = valid & selected
    bad = valid & (marks <= -ADVERSE_BP)
    idx = 2 * np.asarray(bucket)[:, None] + np.array([0, 1])[None, :]

    def counts(mask):
        return np.bincount(idx[mask], minlength=int(idx.max()) + 1)

    return float(np.sum(counts(taken) * counts(bad) / np.maximum(counts(valid), 1)))


def classification_counts(marks, selected, bucket):
    """Count labels before inventory caps, independently of economic bookkeeping."""
    keep = np.isfinite(marks) & selected
    return {
        "labelled": int(keep.sum()),
        "adverse": int((keep & (marks <= -ADVERSE_BP)).sum()),
        "matched_expected": expected_bad_by_bucket(marks, selected, bucket),
        "markout_sum_bp": float(marks[keep].sum(dtype=np.float64)),
    }
