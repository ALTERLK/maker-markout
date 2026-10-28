# More accurate funding forecasts, worse hedge decisions

The model with Deribit inputs returned **3.008%** after fees, slippage and liquidation. The original 28-day funding rule earned **3.645%**. Withholding the additional exchange from both regressions lifted the result to 3.598%. I would drop these external inputs from the hedge policy.

[Design recorded before retrieving the new inputs](https://github.com/ALTERLK/maker-markout/blob/039f1733d279fb06adc3ba20391137103073df9d/docs/reference-design.md) · [Results](../evidence/reference.json) · [Volume and restarts](../evidence/reference_checks.json)

## Where the difference came from

The same 100,000 USDT funds both BTC and ETH. Calendar figures are percentage points of initial capital, split at midnight UTC. The 699 days end on 30 November 2026. Both accounts stayed open over the year boundary.

| Decision | 2025 | Jan–Nov 2026 | Net | Switches | Mark drawdown |
| --- | ---: | ---: | ---: | ---: | ---: |
| Cross-venue model | 2.076 | 0.932 | 3.008% | 32 | 0.786% |
| Binance inputs alone | 2.565 | 1.033 | 3.598% | 24 | 0.526% |
| Same formula, no fitted terms | 2.822 | 0.693 | 3.514% | 21 | 0.474% |
| Original 28-day rule | 2.860 | 0.786 | 3.645% | 26 | 0.474% |
| Earlier 14-day model | 2.664 | 0.956 | 3.620% | 22 | 0.459% |
| Funding fit only | 2.324 | 0.791 | 3.115% | 24 | 0.664% |
| Spread fit only | 2.695 | 0.736 | 3.430% | 20 | 0.474% |
| Free intercepts | 2.175 | 0.960 | 3.135% | 32 | 0.461% |
| Longest tenor | 2.690 | 0.910 | 3.599% | 14 | 0.780% |
| Perpetual | 1.520 | 0.699 | 2.219% | 0 | 0.183% |

I matched the same expiry across venues in all 2,652 later decision opportunities. Accuracy improved across all three funding horizons relative to the untrained version. For example, 7-day mean absolute error fell from 0.678 to 0.591 bp/day. At 14 days the spread error barely moved, from 30.300 to 30.293 bp. The additional venue made both estimates less accurate than the single-venue fit.

The model spent 76.7% of its time in dated contracts against 65.9% for the benchmark. It switched six more times. Relative to the original rule it lost 352.84 USDT in basis P&L, 52.64 in funding and 231.55 in execution costs. August 2025 alone cost about 424 USDT. The deficit was 637.03 USDT overall, with losses on both sleeves. Removing the best relative month took the gap to −0.717 pp. A paired 56-day block interval ran from −1.864 to +0.316 pp.

## Decision under different executions

| Test | Model | Original rule | Difference | 2026 difference |
| --- | ---: | ---: | ---: | ---: |
| Hourly opening reference | 3.008% | 3.645% | −0.637 pp | +0.146 pp |
| One-hour delay and wider slippage | 2.369% | 3.244% | −0.875 pp | +0.089 pp |
| 5% minute volume, earlier final close | 2.934% | 3.667% | −0.732 pp | +0.106 pp |
| Fresh January 2026 account | 0.873% | 0.686% | +0.187 pp | +0.187 pp |

One parent order reached 74.0% of the available hourly volume. A joint minute replay at 5% could only finish both books with the earlier terminal close starting at 01:00 UTC. The 23:00 close and 1% limit failed. Returns in the table use only completely liquidated accounts.

This test failed the [economic criteria](reference-design.md). The known Binance outcomes limit what this retrospective comparison can establish. All trades remain simulated. Deribit observations entered the forecast only.

## Reproduce

After the [development steps](reference-design.md) and the [minute data](reproduction.md), the following commands check fingerprints and recompute the tables.

```bash
python reference_data.py evaluation
python reference_study.py evaluate
python reference_audit.py
```
