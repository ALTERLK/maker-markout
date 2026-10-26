# Can a second venue help time a hedge switch?

The [14-day correction](adaptive.md) increased funding receipts but gave up too much basis. Here I compare the same expiry on two exchanges. A futures premium that widens on Binance alone might correct differently from a market-wide widening. All transactions stay on Binance. The Deribit series supplies information only.

## What would count as a result?

The primary policy is **cross_venue** as implemented in [reference_model.py](../reference_model.py). I selected it on observations through 2024, before collecting the new Deribit inputs for 2025–26. Binance data and earlier outcomes for the later period were already known. This is a retrospective walk-forward study with a fresh input source, subject to research selection. A new calendar sample would be needed for independent confirmation.

I retain the [prior comparison](adaptive-design.md) in full. From 1 January 2025 through 30 November 2026, the 100,000 USDT account must beat the original 28-day rule by at least **0.50 percentage points**, contribute **positive excess in 2026**, beat an untrained counterpart with identical horizons and stay ahead with an extra hour of delay and wider slippage. The hurdle is economic. Paired block intervals, monthly concentration, single-venue performance and a fresh January 2026 start are separate diagnostics. The leading model stays fixed if an ablation wins.

Both accounts hold the same quantities of spot BTC and ETH. The short can move between a linear perpetual and quarterly futures, subject to a five-day roll buffer. Each fill pays 10 bp for spot or 5 bp for futures, plus 2 bp slippage for spot and perpetuals or 5 bp for dated futures. Every opening, closing, resize and switch is charged. A voluntary switch must clear 34 bp between perpetual and dated, or 40 bp between two dated contracts. All fees and slippage apply to the stressed run too, with slippage increased to 5 and 10 bp respectively. The hourly opening print remains a valuation convention. Check capped joint execution separately.

## Inputs and labels

Use [Deribit hourly charts](https://docs.deribit.com/api-reference/market-data/public-get_tradingview_chart_data) with positive volume and [hourly funding history](https://docs.deribit.com/api-reference/market-data/public-get_funding_rate_history). The [inverse futures](https://support.deribit.com/hc/en-us/articles/31424938981533-Inverse-Futures) have different collateral and contract conventions. A difference in relative premiums is a predictor. It does not establish an executable arbitrage.

- At midnight, compare the previous 24-hour median Binance premium over the linear perpetual with the same expiry's Deribit premium over its own perpetual. The external window ends an hour earlier to allow for publication. A missing comparison gives a zero difference. Count all missing observations. A monthly refit cannot use labels ending after 01:00 UTC two calendar days earlier.
- For each eligible contract let P be its Binance premium in bp of spot, T its remaining days and f the prior 28-day mean funding in bp/day. For each horizon H of 7, 14 or 28 days, set h to the smaller of H and T − 5. Start with P − T f and the proportional value (P − T f) h / T.
- The first ridge model corrects f using the realised funding cash per day on one coin over H full days. The second corrects proportional value using the actual change in the futures-minus-perpetual spread less foregone funding over h days. Both targets are gross of transaction costs. The common switch hurdle and ledger account for costs. The final score averages the two corrected values across three horizons.
- The observations are decision opportunities. A date with two eligible contracts can supply two rate examples. These are correlated. Funding features cover changes in rates and the perpetual premium, net taker flow, spot returns and changes in external funding. The term fit adds the cross-venue gap, domestic slope and yield relative to recent funding.
- S is one plus mean absolute daily funding over 28 days, in bp. The funding residual is divided by S, and the spread residual by the square root of h × (T + 28) × S. The 28-day offset keeps very short maturities from dominating. Training weights halve annually. Winsorise scaled responses at training percentiles 2.5 and 97.5. Divide features by their training standard deviations, then cap at three standard deviations. Fit without intercept so a neutral input leaves the prior unchanged. The ridge penalty is half the sum of weights. No realised P&L is clipped.

## Development comparisons

The first three years each start flat. The joint accounts start in January 2023 and carry across December. The currency, gross spot path and tick sizes follow the [original linear study](delivery-design.md).

| Decision | 2022 | 2023 | 2024 | 2023–24 | Joint stress |
| --- | ---: | ---: | ---: | ---: | ---: |
| Multi-horizon, two venues | 0.741% | 2.153% | 5.726% | 8.151% | 7.540% |
| With Binance inputs alone | 0.770% | 1.789% | 6.266% | 8.341% | 7.683% |
| Same horizons without fitting | 0.611% | 1.578% | 1.758% | 3.506% | 3.129% |
| Original 28-day rule | 0.528% | 1.912% | 1.813% | 3.896% | 3.431% |
| Previous 14-day fit | 0.193% | 2.110% | 5.694% | 8.076% | 7.628% |
| Only the funding fit | 0.569% | 2.010% | 5.811% | 8.096% | 7.575% |
| Only the spread fit | 0.734% | 1.550% | 2.612% | 4.354% | 3.994% |
| Free intercepts | 0.661% | 2.309% | 5.166% | 7.730% | 7.294% |
| 7-day funding | 0.436% | 2.160% | 4.413% | 6.812% | 6.237% |
| Perpetual | 0.553% | 2.396% | 4.094% | 6.718% | 6.660% |

I explored direct spread prediction, feature groups, scaling, the role of an intercept, horizon choices, weights on the prior and sensitivity to the switching threshold during development. The [record](../evidence/reference_design.json) covers the fixed specification and its named checks. It does not enumerate every exploratory run. I favoured the multihorizon rule because it cleared the original in each development year without relying on a single choice of horizon. It trailed the single-venue fit in two of three years, so the incremental value of the new feed is an open question.

[Observation builder](../reference_panel.py) · [Data checks](../reference_data.py) · [Runner](../reference_study.py) · [Temporal isolation tests](../tests/test_reference.py)

After the domestic inputs in the [reproduction guide](reproduction.md), use the following commands to check development. Only source fingerprints and aggregate statistics are distributed.

```bash
python reference_data.py development
python reference_study.py design
```
