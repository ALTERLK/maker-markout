# A smaller correction reduced trading costs

The [preselected model](https://github.com/ALTERLK/maker-markout/blob/72d6d5b9d4bbfbbc1dad40139e54ac33436ddb10/docs/positioning-design.md) failed. Its 2.308% net return trailed the original 28-day funding rule by 1.338 percentage points. Even with a lower mean absolute error on the weekly continuation label, it made poor hedge choices. It gave up 1,038 USDT in basis P&L and 335 USDT of funding relative to the benchmark.

One pre-specified diagnostic, **position_only**, finished just ahead at **3.755% versus 3.645%**. The simplified correction used five lagged changes in open interest and long/short ratios around a bounded funding prior. I chose to examine it further after seeing these results. The lead was 0.110 percentage points, well short of the 0.50-point hurdle. The 699-day book is a retrospective simulation with monthly, time-ordered refits. All accounts paid for both sides, position changes and final liquidation.

## Comparison on 100,000 USDT

Annual contributions are percentage points of starting capital. Open positions carry through the year boundary. The final day is 30 November 2026.

| Policy | 2025 | Jan–Nov 2026 | Net | Switches | Mark drawdown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original choice | 1.739 | 0.568 | 2.308% | 25 | 0.507% |
| Original 28-day rule | 2.860 | 0.786 | 3.645% | 26 | 0.474% |
| Positioning-only correction | 2.869 | 0.886 | 3.755% | 19 | 0.456% |
| Without positioning | 1.804 | 0.778 | 2.582% | 21 | 0.507% |
| Bounded prior | 1.520 | 0.699 | 2.219% | 0 | 0.183% |
| Earlier 14-day model | 2.664 | 0.956 | 3.620% | 22 | 0.459% |
| No reduction | 1.966 | 0.689 | 2.655% | 26 | 0.798% |
| 40% reduction | 2.105 | 1.074 | 3.179% | 13 | 0.221% |
| Single weekly review | 1.739 | 0.874 | 2.613% | 22 | 0.507% |
| Uncentred | 1.794 | 0.800 | 2.594% | 16 | 0.485% |
| Longest tenor | 2.690 | 0.910 | 3.599% | 14 | 0.780% |
| Perpetual | 1.520 | 0.699 | 2.219% | 0 | 0.183% |

The five positioning measures were available for all 2,652 eligible asset, day and expiry combinations. The 1,398 evaluation archives contained 402,618 observations. I used a time grid to handle unordered rows. Only past inputs enter the forecasts, with an additional day of lag on positioning. Later outcomes enter fitting only after each label has matured and cleared the embargo.

## What paid for the small lead?

| USDT | Five inputs | 28-day rule | Impact on difference |
| --- | ---: | ---: | ---: |
| Funding | 1,026.43 | 934.30 | +92.13 |
| Basis P&L | 3,460.32 | 3,646.46 | −186.14 |
| Fees | 458.88 | 566.16 | +107.27 |
| Slippage | 272.98 | 369.38 | +96.40 |
| Net | 3,754.89 | 3,645.23 | +109.66 |

Trading less saved 203.67 USDT on 214,543 USDT less turnover. Gross P&L fell 94.01 USDT. BTC lost 39.98 USDT relative to the benchmark and ETH gained 149.64. The largest parent trade represented 44.2% of its hour's volume, compared with 95.6% for the rule. The hourly marks are useful for attribution. The capped minute test is more informative about execution.

## How sensitive is the difference?

| Pricing or cost assumption | Five inputs | 28-day rule | Lead | 2026 lead |
| --- | ---: | ---: | ---: | ---: |
| Standard hourly entries | 3.755% | 3.645% | 0.110 pp | 0.100 pp |
| Extra hour and higher slippage | 3.441% | 3.244% | 0.197 pp | 0.165 pp |
| Double fees | 3.296% | 3.079% | 0.217 pp | 0.174 pp |
| Fresh January 2026 account | 0.757% | 0.686% | 0.070 pp | 0.070 pp |
| 5% minute volume, common early close | 3.756% | 3.667% | 0.089 pp | 0.075 pp |
| Higher slippage at 5% volume | 3.439% | 3.249% | 0.189 pp | 0.142 pp |

For comparable capped tests, start final liquidation at 01:00 UTC on the last day for both accounts. Fill matched quantities only, charge the same fees and slippage and include all intervening funding. The five-input strategy completed 33 parent trades in 1,028 paired fills. Median completion took 25 minutes and the slowest took 463. At 1% minute volume, the five-input book completed in 3,068 pairs and the benchmark could not close in time. The benchmark also failed a 23:00 UTC close at 5%. I assign no relative return to either unfinished comparison.

The small lead is fragile. The correction beat the rule in 10 of 23 months and tied in four. Dropping the best relative month changes the result to −0.137 pp. A paired 56-day block resampling interval spans **−0.532 to +0.787 pp**. Alternative starts won 14 of 23 times with overlapping dates. These checks do not correct for selecting the diagnostic after viewing other results. I would retain the 28-day rule as the default until a fresh test supports the added complexity.

The [execution and selection audit](robustness.md) sizes paired orders before seeing the next minute, tests simple ways to reduce turnover and reports results through 20 December. The [ten-market transfer](positioning-transfer.md) tests the same coefficients with coin collateral.

## Reproduction

Start with the domestic and positioning development data in the [protocol](positioning-design.md). The evaluation and minute runs need the [hourly and minute archives](reproduction.md). The last command is the additional exploratory check.

```bash
python positioning_data.py evaluation
python positioning_study.py evaluate
python positioning_study.py audit
python position_only.py
```

[All policy outcomes](../evidence/positioning.json) · [Preselected model fills](../evidence/positioning_checks.json) · [Five-input audit](../evidence/position_only.json) · [Stress and restart code](../position_only.py)
