# A cash rule lost the benefit of switching hedges

The [preselected policy](https://github.com/ALTERLK/maker-markout/blob/dca4b4fc46c3d50022c063cce67f7e9665e6b097/docs/inverse-design.md) earned **1.69% net** against **1.97%** for the equal-face perpetuals. It failed the relative return test. Two previously specified versions that kept the book invested earned 2.93% and 2.96%. I would reject the cash overlay. I would also require another transfer check before favouring the always-invested models.

[Model and baselines](../evidence/inverse.json) · [Control sensitivities](../evidence/inverse_controls.json) · [Coin wallet implementation](../inverse_book.py)

## What the account earned

Each of eight sleeves starts with 12,500 USDT and uses at most 3,750 USD of matched inverse exposure. All numbers include wallet conversions, futures fees and adverse slippage. The dates are the same 699 UTC days used for the linear study. These are separate simulations with separate starting capital.

| Rule | Net | Hourly mark drawdown | Time-weighted allocation¹ | 2025 gap | 2026 gap |
| --- | ---: | ---: | ---: | ---: | ---: |
| Selected cash rule | 1.690% | 0.668% | 88.5% | -0.234 pp | -0.043 pp |
| Perpetual | 1.967% | 0.535% | 99.3% | 0.000 pp | 0.000 pp |
| Same model, unrestricted switching | 2.925% | 0.536% | 99.3% | 1.042 pp | -0.084 pp |
| Direct ridge forecasts | 2.961% | 0.501% | 99.3% | 1.087 pp | -0.093 pp |
| 28-day funding | 2.550% | 0.555% | 99.3% | 0.612 pp | -0.030 pp |
| 91-day funding | 1.884% | 0.539% | 99.3% | -0.033 pp | -0.050 pp |
| Nearest on mandatory roll | 1.843% | 0.454% | 99.3% | 0.152 pp | -0.277 pp |
| Farthest on mandatory roll | 1.843% | 0.454% | 99.3% | 0.152 pp | -0.277 pp |
| Roll to longest available | 2.192% | 0.634% | 99.3% | 0.509 pp | -0.284 pp |
| Cash rule with 28-day funding | 1.525% | 0.737% | 81.4% | -0.280 pp | -0.162 pp |
| Cash rule with 91-day funding | 1.786% | 0.537% | 85.2% | -0.117 pp | -0.065 pp |
| Cash rule with direct ridge | 2.130% | 0.552% | 92.0% | 0.166 pp | -0.004 pp |

¹ Average fraction of the 30,000 USD face budget used across assets and hours. The final five days are reserved for liquidation. The two right columns are contributions to excess return on initial capital, relative to perpetuals. The final calendar year ends on 30 November.

## Where the difference came from

| Contribution, USDT | Cash rule | Passive | Effect on gap |
| --- | ---: | ---: | ---: |
| Funding valued in quote units | 2140.90 | 2155.41 | -14.51 |
| Basis and coin conversion effects | 136.46 | -63.93 | 200.38 |
| Fees | -400.05 | -93.41 | -306.65 |
| Slippage | -187.59 | -30.70 | -156.89 |
| Net P&L | 1689.70 | 1967.37 | -277.67 |

The overlay introduced a cash decision and a restriction on which hedges could be entered while funding was positive. It paid 463.54 USDT more in fees and slippage than the passive book. The pre-cost improvement was only 185.87. Moving between cash and collateral increased turnover despite spending less time invested. The residual includes the currency move between a settlement and the subsequent coin conversion.

The selected model's average absolute funding error was 1.107 bp per day across 5,144 matured targets, versus 1.342 for 28-day funding. Better funding forecasts did not ensure lower execution costs. The selected result trailed in six of eight sleeves. Its 56-day paired block interval against perpetuals spanned −0.73 to +0.04 percentage points.

## How much of the result transfers?

Removing the overlay from the anchored model lifted the gap to +0.958 points over perpetuals. The alternative unanchored regression added +0.994 points. Both improved on six sleeves and tied in two. Both gave up some of their lead during 2026. Keeping all eight assets matters because quarterly availability changed during the test. Relative gains on these controls are secondary results and did not pass an independent model-selection test.

The [exchange upgrade notice](https://www.binance.com/en-TR/support/announcement/detail/98a53406e1ef489fae140ae15106afca) explains why all eight histories lack the 30 June 2026 08:00 UTC funding event. After the initial input check stopped the run, I added a single cancellation to the expected grid before evaluating P&L. All other eight-hour anchors remain mandatory. I retained additional payments between anchors. The test uses 16,768 settlement observations.

### Sensitivity of the secondary controls

The direct ridge control gained 0.411 percentage points over trailing 28-day funding. A 56-day paired block interval put that gap at +0.034 to +0.837 points. Against perpetuals, the interval widened to −0.036 to +2.448. These comparisons were examined after the main result. They are sensitive to the block length and do not correct for selecting among strategies.

With twice the fees and slippage and an extra hour of delay, the direct model returned 2.552%, the anchored version 2.580% and perpetuals 1.855%. At 1% participation the corresponding figures were 2.911%, 2.902% and 1.970%. The [next test](inverse-transfer-design.md) holds out two other contracts from both regressions throughout the sample.

The [results on BTC and ETH](inverse-transfer.md) now show how the direct forecasts transferred and which simpler rules performed better.

## Reproduce

Start with [development](inverse-design.md). Use the same cache for the following commands.

```bash
python inverse_archives.py --subset evaluation
python inverse.py evaluate
python inverse_transfer.py controls
```
