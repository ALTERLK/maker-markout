# Does learning the error improve a 28-day funding rule?

The earlier [linear hedge model](delivery.md) lost 0.302 percentage points to the 28-day rule and lagged in both calendar years. Here the benchmark is the published **average_trailing28** account, which earned 3.645229% after costs. I already know the period and its aggregate results. I am recording the new choice here before calculating its returns for that period. This is a retrospective comparison with walk-forward fits. It cannot restore the original time holdout.

## Decision criteria

- Retain the BTC and ETH spot trades, liabilities, margin floor, contract eligibility and 100,000 USDT capital from the [first contract test](delivery-design.md). Use the same 699 days from 1 January 2025 to 30 November 2026. Reproduce the old benchmark to six decimal places. Model and benchmark pay the same fees and slippage.
- Require a lead of at least **0.50 percentage points** on starting capital, a **positive incremental contribution in January–November 2026**, a positive difference under the earlier one-hour delay and higher slippage, and a win over the same horizon with learned corrections switched off. These are economic thresholds. Report paired intervals separately.
- Give results for a new account started in January 2026, a different experiment from measuring the continuous book's 2026 P&L. Keep the original policy name even if another variant wins. Compare cash flows, trades and drawdown. Check whether simultaneous minute execution at 5% of volume per leg can reproduce the main comparison using the same 01:00 UTC final liquidation as the [earlier capacity study](delivery.md).

## Hypothesis and fitting

The old model tried to learn a funding level across very different regimes. The updated [model](../adaptive.py) uses past 28-day funding as its starting estimate. Each monthly ridge fit learns a correction to that estimate. A second model learns the error in proportional spread convergence after subtracting lost funding. It adjusts the daily spread estimate only over the shorter of 14 days and the remaining time to mandatory roll.

For tenor T, current premium P in basis points and daily forecast f, the score averages P − T × f and the predicted net convergence over that shorter period. The first component extrapolates a near-term forecast to maturity. That can amplify even small errors at long tenors. A switch must still clear the 34 bp or 40 bp round-trip hurdle used by the original code. The uncorrected 14-day control retains both the formula and the switch threshold.

I divide training errors by one plus the daily mean absolute funding paid over the last 28 days in bp. Inputs include changes in funding, the perpetual premium, signed trade flow, spot volatility and returns. The term model adds the slope of the curve, time to expiry, premium relative to funding and changes in the contract yield. All inputs stop before midnight. Labels start at 01:00 UTC and finish at least 47 hours before a monthly fit. Training weights halve each year, the penalty is half the sum of weights and scaled residuals are clipped to ±2 in training. Realised account P&L is uncapped.

## Development only

I compared five corrections and eight controls. The [full development record](../evidence/adaptive_design.json) includes the 2022 diagnostic and the 2023–24 continuous account. I inspected the development comparisons before writing the ranking formula. It chooses the highest improvement over 28-day funding after removing each strategy's strongest relative month, taking the worse of base and stressed results. This is a development choice, subject to selection bias.

| Policy | 2023–24 net | Stress | 2022 net | 2023–24 switches |
| --- | ---: | ---: | ---: | ---: |
| Chosen 14-day correction | 8.076% | 7.628% | 0.193% | 25 |
| Both horizons | 7.322% | 7.003% | 0.179% | 18 |
| 56 days | 6.453% | 6.186% | 0.362% | 14 |
| Spread only, 56 days | 6.112% | 5.841% | 0.471% | 15 |
| Funding only, 56 days | 5.696% | 5.192% | 0.382% | 27 |
| Original 28-day rule | 3.896% | 3.431% | 0.528% | 22 |
| 14-day window without corrections | 3.533% | 3.127% | 0.601% | 21 |
| 7-day funding | 6.812% | 6.237% | 0.436% | 36 |
| 91-day funding | 4.928% | 4.419% | 0.610% | 28 |
| Perpetual | 6.718% | 6.660% | 0.553% | 0 |

The chosen rule earned most of its advantage in 2024. It trailed both 28-day controls in 2022. Across the three development years the 14-day funding error fell from 1.510 to 1.238 bp per day, while the 56-day error rose from 1.774 to 1.896. Shorter-horizon accuracy need not translate into a better holding decision.

[Experiment runner](../adaptive_study.py) · [Training boundary tests](../tests/test_adaptive.py)

Use the development and later input steps in the [reproduction guide](reproduction.md). Both commands compare recomputed records with published values once available.

```bash
python adaptive_study.py design
python adaptive_study.py evaluate
```
