# When is a funding forecast worth trading?

**Decision.** The matched BTC and ETH book gained **1.54% net** over 699 days. Keeping the hedge on earned **2.22%** under the same assumptions. The model would have to justify its turnover before it could replace that simpler policy.

[Decision recorded before evaluation](https://github.com/ALTERLK/maker-markout/commit/733417d187cbcb0bdd332b9ecb427e5c634057ae) · [Design](carry-design.md) · [Monthly results and stress tests](../evidence/carry.json) · [Evaluation file hashes](../evidence/carry_evaluation_files.json)

## What changed from market making

A short-horizon price forecast has very little room to pay for execution. The carry experiment asks a separate question. Can a longer holding period collect enough funding to pay for both opening and closing a matched hedge? There is no claim that the original quoting rule became profitable.

Each sleeve holds spot and shorts an equal quantity of the matching perpetual. The combined directional exposure from a common price change cancels in base units. The remaining risks include fluctuations in the premium, changing funding, unhedged time between fills, collateral constraints and venue failure. A positive return requires enough realised funding and basis convergence to pay all four transactions in a round trip.

A regularised forecast estimates the next 28 days of funding plus the change in the spot–perpetual basis. At 00:00 UTC it can see only previous hours and earlier funding. The two legs execute at 01:00 using prices adjusted for adverse slippage. The gap between the 38 bp entry threshold and zero exit threshold limits churning. All 23 monthly model fits use matured labels. The holdout begins in cash on 1 January 2025 and closes at 23:00 UTC on 30 November 2026.

![Cumulative net returns of the three hedges and the cost stresses](carry.svg)

## Where the money came from

Values are USDT on **100,000 total starting capital**, including idle cash and collateral. All returns are cumulative simulations. Fees cost 10 bp for spot and 5 bp for the short. Each trade also incurs 2 bp adverse slippage per leg.

| Policy | Funding | Basis P&L | Fees | Slippage | Net P&L | Net return | Hourly close drawdown |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Ridge forecast | 2,207.38 | 22.90 | 543.02 | 144.79 | **1,542.47** | **1.54%** | 0.194% |
| Trailing funding | 2,230.91 | −3.05 | 291.68 | 77.77 | 1,858.41 | 1.86% | 0.201% |
| Always hedged | 2,433.11 | −7.93 | 162.78 | 43.40 | 2,219.00 | 2.22% | 0.176% |
| Cash | 0 | 0 | 0 | 0 | 0 | 0% | 0% |

BTC contributed 970.91 USDT and ETH 571.56. The model opened 12 positions across both sleeves, resized seven times and paid to close all 12. Seventeen of 23 months were positive. Hourly close drawdown cannot capture intrahour price excursions or temporary leg exposure.

**The model gave up 676.53 USDT relative to passive carry.** Trading 723,964 USDT of two-leg notional against 217,022 USDT for the passive book cost an additional 481.63 USDT in execution. The model also received 225.73 USDT less funding. Better basis P&L offset 30.83 USDT of that deficit. Figures are rounded separately.

Model selection used 2023–24 data only. Validation error for the learned rule was 37.42 bp against 47.02 bp for trailing funding. That advantage reversed on 1,342 matured asset-day labels in the evaluation period. Mean absolute error was 18.54 bp versus 17.76 bp for the trailing forecast. A reduction in prediction error on one period did not carry into the next.

## How much confidence is justified?

- Raising slippage to 10 bp on every leg left **+0.96%**. Doubling fees left **+1.00%**. A one-hour execution delay left **+1.53%**.
- Halving positive funding while charging all negative funding left **+0.30%**. Combining that haircut, an extra hour of delay and 5 bp slippage left **+0.07%**. A funding regime shift could erase the remaining margin.
- A paired 28-day circular block bootstrap placed the central 95% of net return draws versus cash at +0.84% to +2.25%. Against passive carry the range was −1.00 to −0.37 percentage points. The 56-day check was −1.03 to −0.35 points against passive. The exercise resamples this realised path of daily P&L without refitting or reselecting a model. It cannot establish a future profit probability.
- There were no missing execution hours. For each asset, 24 missing mark hours required three funding-price proxies. The model held no inventory at those six times. The passive comparison used all six. The hourly mark open is itself an approximation of the settlement reference.
- The minimum stressed collateral ratio was 1.35 times marked short value for the learned policy. The test omits exchange outages, asynchronous hedge execution, tier-specific liquidation and the opportunity cost of stablecoin balances.

## What if the two legs do not fill together?

The primary return uses a scheduled hourly open plus adverse slippage. After reading the result, I held all 31 paired changes in position fixed and checked them against [92 public minute archives](../evidence/carry_execution_files.json). The check uses each minute’s quote volume divided by base volume as a volume-weighted average price (VWAP). The two legs retain the original fees and pay a further 2 bp of slippage each way. The comparison does not change forecasts, quantities, funding or the primary return.

| Price reference | Ridge net USDT | Always hedged net USDT |
| --- | ---: | ---: |
| Hour open, reconstructed from minute data | 1,542.47 | 2,219.00 |
| Same-minute VWAP | 1,549.94 | 2,230.85 |
| Spot one minute later | 1,570.43 | 2,187.53 |
| Perpetual one minute later | 1,514.43 | 2,251.30 |
| Worst print for each leg in its first minute | 948.33 | 2,021.84 |
| Five equal-time slices at each minute’s VWAP | 1,541.01 | 2,217.03 |
| Five slices with adverse prices at each minute’s extremes | 924.70 | 2,049.00 |

The largest spot order represented **17.33% of its minute’s reported volume**. That makes an immediate fill at the average price a weak assumption. I then divided each order into five predetermined matched slices at one-minute intervals. Size is rounded in lots of 0.001 with the remainder allocated to the earliest slices. No slice depends on future volume.

This reduced the largest spot share to **3.47%** and the 95th percentile from 5.39% to 1.16%. The maximum perpetual share fell from 0.84% to 0.19%. The five-minute schedule produced 155 paired child orders and kept the net result within 9 USDT of the single-minute VWAP case. These are **post hoc execution sensitivities** on the same period. Market volume is not available depth. The study cannot estimate queue priority or the impact of an actual order.

[Single-minute sensitivity](../evidence/minute_stress.json) · [Five-minute sensitivity](../evidence/slicing.json) · [Pricing code](../minute_stress.py)

## Reproduction

From the repository root with the pinned Python packages, use a local cache outside version control. No exchange credentials or trade permissions are used.

```bash
python archives.py --subset development --jobs 4
python carry.py design
python archives.py --subset evaluation --jobs 4
python carry.py evaluate
python reconcile.py
python archives.py --subset execution --jobs 4
python minute_stress.py
```

The first two commands reproduce the selection from development files alone. The next two rebuild the evaluation. The independent [cash-flow implementation](../reconcile.py) books purchases, short proceeds and the outstanding liabilities instead of accumulating price changes. It checked **469,728 hourly balances** across two assets, two policies and seven cost scenarios to within 0.000001 USDT. See [source details](extension.md) for time alignment, data gaps and the limits of the retrospective split.
