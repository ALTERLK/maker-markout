# Carry decision record

**Primary endpoint** — total change in a 100,000 USDT simulated account after both legs are closed, from 1 January 2025 through 30 November 2026 UTC. The secondary question is whether the signal improves on a continuously hedged book after exactly the same costs. Both differences will be reported.

## Model choice

The [design run](../evidence/carry_design.json) uses the [development files only](extension.md). Data from January 2021 start the feature history. Each monthly refit uses earlier examples whose 28-day labels end at least one complete day before refit. Training targets are clipped to ±300 bp. Features are built separately for each asset and pooled for fitting. Only past funding, basis, flow, turnover, spot trends, realised volatility and the asset identifier enter the model. The 38 inputs cover one, seven, 28 and 56 days.

The comparison spans 1 January 2023 through 31 December 2024. It covers extremely randomised trees, histogram gradient boosting and standardised ridge regression at three pairs of entry and exit thresholds. The score is cumulative net percentage return minus half the hourly close maximum drawdown in percentage points. The primary model must be one of the nine learned rules. The cash, passive and trailing-funding controls remain visible even when they beat the model.

| Rule | Entry / exit, bp | Validation net | Maximum drawdown |
| --- | ---: | ---: | ---: |
| Ridge | 38 / 0 | 6.54% | 0.73% |
| Extra trees | 38 / 0 | 6.39% | 0.64% |
| Boosted trees | 38 / 0 | 5.94% | 0.69% |
| Trailing 28-day funding | 38 / 0 | 6.55% | 0.73% |
| Always hedged | — | 6.72% | 0.73% |

**Fixed rule.** Refit ridge with a training-only standardiser and penalty 400 on the first UTC day of each month. Keep the design fixed as new labels mature. Enter when the forecast reaches 38 bp and remain invested until the forecast goes below zero. The gap is approximately a full round trip. The trailing control uses the last 28 days of signed funding, with the same thresholds. The always-hedged control enters at the first scheduled execution. Cash earns zero. Relative performance against controls is not part of model selection.

## Accounting

Two independent 50,000 USDT sleeves each buy spot and sell the same quantity of the matching linear perpetual. Size to 30% of sleeve equity at the last completed spot close. Round down to 0.001 base units. If the spot weight leaves a 20–40% band, reset at the next eligible rebalance. Existing inventory earns or pays the midnight settlement before trading. A failed order leaves that position in place for the day. Both legs close at the 23:00 UTC open of the final day. The run stops if that close is unavailable.

Charge 10 bp on spot and 5 bp on the perpetual at each trade, plus 2 bp adverse slippage **per leg per side**. Fees apply to slipped notional. These are fixed assumptions informed by the [spot fee table](https://www.binance.com/en/fee/trading) and [futures fee examples](https://www.binance.com/en/support/faq/detail/360033544231). No VIP tier, maker rebate, yield on cash or trading promotion enters. [Funding](https://www.binance.com/en/support/faq/detail/360033525031) is signed and settles on the short quantity actually held.

The portfolio has no borrowed spot. Assign remaining sleeve equity to the short, check collateral against 10% of marked short value at the open and at the hourly mark high and stop the experiment on a breach. This is a stress guard, not an exchange liquidation engine. The simulation assumes simultaneous trading at hourly open references, immediate collateral transfers and fees paid in quote units. It cannot establish achievable fills, exposure during legging, funding-rule stability, exchange solvency or stablecoin parity.

## Falsification

- Re-run with 5 and 10 bp slippage, doubled fees, a one-hour extra delay and a 50% haircut to positive funding receipts. Negative payments persist in full. The joint stress combines 5 bp, the extra hour and the haircut.
- Resample daily net changes jointly across the two sleeves and their paired controls in 10,000 circular 28- and 56-day block draws. Quote the 2.5th and 97.5th percentiles as a dependence sensitivity check. Overlapping labels and changing regimes limit inference.
- Report monthly totals, drawdown, turnover, participation, funding, basis, costs, net P&L and model error. A positive backtest alone does not establish an edge from the forecast or justify deployment.

The [selected configuration](../evidence/carry_design.json) and [runner](../carry.py) define the test before loading the evaluation archives. No thresholds are chosen on those outcomes.
