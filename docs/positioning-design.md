# How much is the option to switch worth?

A short quarterly future can outperform a perpetual over the next month yet be a poor choice today. A trader can wait, change hedges later and avoid several expensive reversals. The [earlier forecast](reference.md) paid for six extra switches. I test whether an estimate of the relative value of **starting in either hedge** can make the timing decision more selective.

This is the final planned model on these two linear markets and this 699-day sample. I selected **switch_value** using 2021–24 history before retrieving the later positioning archives. The domestic market period and the outcomes of prior models are familiar. Every fit is forward in time, but this is another retrospective model comparison. Performance cannot be interpreted as an untouched investment track record.

## Test and controls

Keep the original 100,000 USDT spot quantities, short hedge, liquidation, costs, benchmark, and [decision criteria](adaptive-design.md). No leverage change, extra collateral income or change to the 1 January 2025 start. The metric is net return after fees and adverse slippage. Require at least +0.50 percentage points over the original 28-day funding rule, positive excess in January–November 2026 on the continuous book, a positive gap under higher slippage and delay, and a positive difference from the bounded prior alone.

The untrained bounded signal seldom changes contracts. The original unconstrained 28-day rule stays the main comparison. A second fit without positioning data tests the extra data's contribution. The [shared account harness](../hedge_study.py) also reports the earlier correction, perpetual, longest tenor, 7-day rate and a distinct January 2026 restart. Alternative versions remain diagnostics regardless of rank.

## From a realised path to a monthly fit

1. Start with the previous 24 hours' median premium P, tenor T and trailing 28-day mean funding f. Bound P − T f to ±17 bp, the cost of changing from a perpetual to a dated future once. That is the prior.
2. Construct **training labels** using only completed 28-day paths. End sooner at the five-day roll boundary. Work backwards from a zero terminal advantage, or subtract a final switch into the perpetual if a roll is compulsory. Each day adds the drop in the dated-minus-perpetual spread less funding forgone. At a future review, bound the remaining advantage in either direction by the then-current cost of crossing both legs. This is an optimistic future switching option, confined to training. No future choice enters a replay order.
3. Fit three ridge corrections using review intervals of 3, 7 and 14 days. Use inputs available at midnight and start each label at 01:00 UTC. Require two date boundaries between the last label endpoint and the next monthly fit, a gap of at least 47 hours. Exclude labels with missing daily prints. Score the opportunity even when its eventual label is missing.
4. Scale residuals by the square root of the initial holding days times (T + 28) times one plus the prior mean absolute daily funding in bp. Weight by a one-year half-life. Subtract the training mean, divide by training standard deviation and clip predictors to ±3. Winsorise training responses at 2.5% and 97.5%. Use zero intercept and a ridge penalty of half the sum of weights.
5. Average the three predictions and reduce the value by 20% to allow for optimistic continuation. Double the one-way value to use the original round-trip threshold. The ledger still pays every actual crossing. Compare 0% and 40% reductions separately.

The [inputs](../positioning_data.py) include open interest, the long/short position ratio for top traders and the overall long/short account ratio from the [Binance public archive](https://data.binance.vision/?prefix=data/futures/um/daily/metrics/). For related field descriptions, see the [market data documentation](https://developers.binance.com/en/docs/catalog/core-trading-derivatives-trading-usd-s-m-futures/api/rest-api/market-data). Use the median of at least 144 unique valid five-minute readings. Conflicting records invalidate their slot. Only days ending at least 24 hours before the decision enter 7- and 28-day log changes. A missing change gives a neutral raw change of zero. Other predictors are carry relative to 7- and 28-day funding, curve slope, changes in the perpetual premium and funding, signed trade flow and spot returns.

## Development observations

The 2,498 available daily archives contained 733,201 rows, 14,372 repeats and no conflicting slots in the fields used. All five positioning changes were available on 2,347 of 3,095 decisions. The three annual tests each start in cash. Joint results carry positions from January 2023 through December 2024.

| Policy | 2022 | 2023 | 2024 | Joint | Joint stress |
| --- | ---: | ---: | ---: | ---: | ---: |
| Learned switch value | 0.706% | 2.112% | 5.148% | 7.519% | 7.169% |
| Original 28-day rule | 0.528% | 1.912% | 1.813% | 3.896% | 3.431% |
| Bounded prior alone | 0.812% | 2.396% | 4.094% | 6.718% | 6.660% |
| No positioning inputs | 0.706% | 2.181% | 4.279% | 6.694% | 6.413% |
| Positioning inputs alone | 0.742% | 2.112% | 2.834% | 4.998% | 4.508% |
| Single weekly review | 0.846% | 2.112% | 5.438% | 7.816% | 7.426% |
| 40% reduction | 0.868% | 2.396% | 4.586% | 7.226% | 7.011% |
| No reduction | 0.650% | 2.223% | 4.932% | 7.408% | 6.973% |
| Without centring | 0.709% | 2.110% | 4.760% | 7.119% | 6.798% |
| Earlier correction | 0.193% | 2.110% | 5.694% | 8.076% | 7.628% |
| Perpetual | 0.553% | 2.396% | 4.094% | 6.718% | 6.660% |

I compared horizons, label scaling, feature groups, intercept and centring, different bounds on the funding prior, and reductions in the switch value on development data. I chose the three-horizon estimate for stability across calendar years. Its incremental gain over the bounded prior came from 2024. The single weekly fit earned more in the joint account. This selection process limits the evidence from the development table.

[Development results](../evidence/positioning_design.json) · [Implementation](../positioning_model.py) · [Boundary tests](../tests/test_positioning.py)

The [domestic inputs](reproduction.md) are also required. The commands below verify the fingerprints and the development record.

```bash
python positioning_data.py development
python positioning_study.py design
```
