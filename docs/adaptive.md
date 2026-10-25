# What did the funding correction buy?

The [14-day model selected on development data](https://github.com/ALTERLK/maker-markout/tree/630d823b8b94388a0280cd79518e08380531faeb) cut four hedge switches and paid 92.84 USDT less in fees and slippage. It still finished **25.15 USDT behind** the original 28-day rule on a 100,000 USDT account. The 2026 lead fell short of the 2025 deficit.

## The same 699 days

Each column uses the same spot orders, position limits, contract eligibility, funding timestamps, costs and closing hour. Returns are cumulative after fees and slippage. Calendar contributions are percentage points of initial capital, with positions carried across December. January–November is the entire 2026 sample.

| Hedge policy | 2025 | 2026 | Total | Switches | Mark drawdown |
| --- | ---: | ---: | ---: | ---: | ---: |
| 28-day funding, original | +2.860 | +0.786 | 3.645% | 26 | 0.474% |
| Learned 14-day correction | +2.664 | +0.956 | 3.620% | 22 | 0.459% |
| Same 14-day horizon, no correction | +2.822 | +0.693 | 3.514% | 21 | 0.474% |
| Longest eligible future | +2.690 | +0.910 | 3.599% | 14 | 0.780% |
| Perpetual | +1.520 | +0.699 | 2.219% | 0 | 0.183% |

The 14-day correction added 0.106 points relative to its own untrained version. Reducing the holding horizon itself cost 0.131 relative to the original rule. The [predefined economic test](adaptive-design.md) therefore failed. A paired 56-day block resampling interval for the difference from the original rule spans −0.709 to +0.621 points. BTC contributed −0.334 points and ETH +0.309. Neither the sign nor the source of the edge was stable.

## Why improving the forecast did so little

Across 1,370 eligible cases, the mean absolute error in 14-day funding fell from 0.640 to 0.630 bp per day. In 2,598 expiry comparisons the mean absolute error in relative spread returns rose from 2.216 to 2.286 bp per day. The score multiplies a short funding forecast by the remaining tenor. A small error can change the choice of hedge for weeks.

| Change from original rule | USDT |
| --- | ---: |
| Funding received | +266.82 |
| Change in basis P&L | −384.81 |
| Fees saved | +61.06 |
| Slippage saved | +31.77 |
| Net difference, before rounding components | −25.15 |

## Execution and calendar sensitivity

| Comparison | Model | Original | Difference | 2026 difference |
| --- | ---: | ---: | ---: | ---: |
| Standard hourly reference | 3.620% | 3.645% | −0.025 pp | +0.171 pp |
| Extra hour and wider slippage | 3.152% | 3.244% | −0.093 pp | +0.165 pp |
| Minute VWAP, 5% cap, early final close | 3.549% | 3.667% | −0.118 pp | +0.127 pp |
| Fresh account from January 2026 | 0.854% | 0.686% | +0.168 pp | +0.168 pp |

The 01:00 UTC first-print convention is a pricing reference. A parent order reached 193% of its leg's hourly volume. With joint fills capped at 5% per leg per minute, closing from 23:00 UTC on the last day did not complete. Starting the final close at 01:00 UTC for both sides completed the orders, with the slowest model order taking 996 minutes. A 1% cap failed. The simulations cannot establish live execution quality.

Restarting both accounts on each first of the month gives a positive gap in 22 of 23 trials. They share a final date and much of the same P&L. None replaces the original January 2025 start. The dates and previous results were already known when the correction was designed.

## Replication

After the hourly and minute archive steps in the [reproduction guide](reproduction.md), run the following commands. They compare new computations against the frozen records.

```bash
python adaptive_study.py design
python adaptive_study.py evaluate
python adaptive_audit.py
```

[Forecasts and comparisons](../evidence/adaptive.json) · [Minute tests and starts](../evidence/adaptive_checks.json) · [Cash reconstruction](../adaptive_audit.py) · [Design](adaptive-design.md)
