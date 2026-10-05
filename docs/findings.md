# Should a passive quote survive a risk screen?

A market maker can be right about the direction of a short price move and still lose on the trade. The quotes that get hit are a selected sample. A screen can also remove precisely the offsets that would have brought inventory back towards zero. Both effects matter in this experiment.

## What the score means

For a simulated execution at time *f*, limit price *p* and sign *s* (+1 for a bid, −1 for an ask), the signed five-second markout in basis points is

```text
m = 10,000 × s × (mid(f + 5 seconds) / p − 1).
```

The target is the probability of *m* ≤ −1 bp given a fill and information available before submission. A second model uses −5 bp to study larger losses. Both scores exclude fees. The ledger charges fees on turnover separately. The five-second marks overlap in time, so summing them would double count exposure. The cash ledger instead carries actual simulated inventory between trades.

### Data boundary

The [source files](https://docs.tardis.dev/downloadable-csv-files/data-types) contain reconstructed top-of-book quotes, aggressor-side trades and derivatives updates for BTCUSDT linear perpetuals on Binance Futures and Bybit. The main sample spans 1 December 2023 to 1 November 2026, one UTC date per month. It contains **102,512,529 quote updates, 180,191,989 trades and 11,663,549 derivatives updates**. Validation excluded 65 derivatives rows. The collector and exchange clocks serve different purposes.

- For a decision at *t*, an observation is admissible only when both timestamps are strictly earlier than *t*. Stable sorting preserves source order at ties. A stale local quote disables the side. A stale peer quote sets its features to zero and clears a freshness flag.
- Execution uses the exchange clock after entry latency. To label a fill, the engine takes the most recent exchange midpoint at or before the five-second horizon with a two-second freshness limit. There were 767,576 potential fills on held-out dates. Exactly 52 lacked usable future marks. Those fills remain eligible for the ledger.
- The study starts afresh each day. Funding uses the last visible estimate before each intraday boundary, with a 30-second age limit. This approximates the charge. It does not reconstruct the final account statement. Across the full panel, all 144 intraday boundaries had an estimate. The ledger carries forward 1,674 stale interim equity marks. This affects drawdown resolution.

### Models and evaluation

The first 12 dates supply the initial training sample. Each refit adds four previous test dates. A venue pair never straddles a fold. Six tests cover 24 UTC dates from December 2024 through November 2026. Dates are the first of each month throughout. The data say little about how a portfolio performs across consecutive days.

The logistic baseline uses quoted spread, signed top-level imbalance, one-second signed flow, trailing 30-second volatility, side and venue. The local tree model adds order-book changes, quote age, recent returns and activity, funding, basis and mark deviations. The full model also observes peer book pressure, flow, returns, volatility, freshness and the inter-venue midpoint gap. Directional quantities are oriented to the quote side.

Each boosted ensemble uses 80 histogram trees, at most 15 leaves per tree, 200 observations per leaf at minimum, learning rate 0.08, L2 penalty 10 and no early stopping. The settings stay fixed across folds. For each venue, the primary filter rejects scores above the 80th percentile of eligible quote scores on the last three training dates. Realised retention on the test set can depart from 80%.

## 1. Routine adverse selection

| Prediction model | Pooled ROC AUC | Mean venue-day AUC | Average precision | Brier score |
| --- | ---: | ---: | ---: | ---: |
| Logistic baseline | 0.5271 | 0.5334 | 0.4826 | 0.24836 |
| Local trees | 0.5434 | 0.5477 | 0.4937 | 0.24699 |
| Two-venue trees | 0.5478 | 0.5509 | 0.4972 | 0.24660 |

**How much of the apparent improvement comes from quoting less?** A two-sided policy produced 355,558 adverse labels among 767,524 labelled potential fills (46.33%). The screen requested 74.80% of eligible sides and retained 241,416 adverse labels among 541,150 fills (44.61%). That 1.71 percentage point difference partly reflects changes in activity.

For each venue × date × UTC hour × side, let *N* be labelled fills, *A* adverse fills and *K* retained labelled fills. Uniform retention of *K* fills would give *K × A / N* expected adverse labels. Sum that expectation across cells and divide by total *K*. This control is diagnostic because the realised fill count is only known after execution.

The matched reference was **45.48%**, leaving a **0.868 percentage point** reduction (95% paired date bootstrap **0.628 to 1.126**). The difference was positive on 24 of 24 dates after combining venues and separately positive in aggregate on Binance Futures (0.768 pp) and Bybit (0.984 pp). It varied from 0.250 to 1.516 pp across the six folds. The corresponding matched reduction for the logistic filter was 0.255 pp at its own coverage.

The bootstrap resamples 24 UTC dates with replacement 5,000 times, always keeping both venues together. Each replicate recomputes the ratios of sums. It conditions on fitted predictions, does not refit the models and cannot eliminate regime or calendar selection effects. Matching also leaves intrahour volatility uncontrolled.

## 2. Executable constraints change the decision

![Matched reductions and net costs across four replay rules](execution.svg)

| Main scenario | Two-sided | Logistic | Two-venue trees |
| --- | ---: | ---: | ---: |
| Requested sides | 8,285,316 | 6,654,528 | 6,197,245 |
| Executions after inventory cap | 643,289 | 478,303 | 434,897 |
| Adverse among labelled executions | 46.91% | 45.22% | 45.15% |
| Time at absolute inventory limit | 25.77% | 27.27% | 28.02% |
| Worst venue-day drawdown (USDT) | 1,029.75 | 707.09 | 817.06 |
| Net per maker turnover (bp) | −2.135 | −2.126 | −2.115 |

A passive lot is 0.002 BTC. A five-lot cap limits absolute inventory to 0.010 BTC per venue. The simulator checks capacity before matching either side. It charges one basis point on maker fills and five basis points on closing trades, closes residual inventory across the spread and applies signed funding. These costs are scenario inputs. The model never assumes a particular exchange account tier.

The full policy generated 77.47 million USDT of hypothetical maker turnover. Gross P&L at the final midpoint was −8,626.82 USDT. Adding 0.36 of funding and deducting 7,746.65 in maker fees, 14.55 in exit fees and 0.02 in closing spread gave **−16,387.69 USDT** after rounding. Net losses were 8,641.04 and 24,134.34 USDT under zero and two basis points of maker fees respectively.

The filtered policy reduced turnover. After normalising by turnover, it improved the result by just **0.020 bp**. It also held inventory at the limit more often. Even under zero maker fees the rule lost money. This is sufficient to reject the current quoting policy for deployment.

The primary fill rule demands opposite-side volume strictly through the limit and may systematically exclude profitable touches. The alternate queue rule uses the displayed size at arrival when the order joins the top. Neither rule reconstructs cancellations, hidden liquidity, partial fills, the counterfactual market response or exact queue position. Before using the filter for execution I would need measured fill probabilities, cancellation timing and an inventory-aware offset policy.

## 3. Exploratory tail-risk model

The weak economic result prompted a separate question. Can the same features identify unusually large moves? This analysis was added after looking at the primary results. It does not set the main quote threshold or drive the P&L above.

![Observed tail-event rates and fold-wise comparison against realised volatility](tail-risk.svg)

Of 767,524 simulated fills, **29,228 (3.81%)** had a five-second loss of at least 5 bp. The top predicted decile contained 10,581 of those events (36.20%). Its event rate was 13.79% versus 0.49% in the lowest decile. Deciles describe pooled held-out ranks. Their boundaries use the complete evaluation sample and are unsuitable as online thresholds.

| Tail model | Pooled ROC AUC | Mean venue-day AUC | Average precision | Brier score |
| --- | ---: | ---: | ---: | ---: |
| Volatility, venue and side | 0.7523 | 0.6948 | 0.12335 | 0.035038 |
| Local trees | 0.7567 | 0.7279 | 0.12256 | 0.035018 |
| Two-venue trees | 0.7585 | 0.7298 | 0.12318 | 0.034996 |

Volatility alone explains much of the pooled ranking. The control even has marginally higher pooled average precision. Giving each venue-day equal weight reduces the influence of unusually active sessions. On that measure the full model gained **0.0350 AUC** over the volatility control (paired 95% interval 0.0238 to 0.0487) and only **0.0019** over local features (0.0006 to 0.0031). Local order flow and book state account for most of the incremental ranking power.

## 4. A separate date and a read-only stream

**1 December 2026.** The last fold trained through 1 July 2026. I kept the models and cutoffs unchanged on a later date outside all six tests. Of 51,980 labelled fills on that date, 2,761 met the tail definition. Tail ROC AUC was 0.7506 against 0.7382 for volatility. Primary AUC slipped to 0.5247, the matched difference was 1.209 pp and net P&L was still −1.978 bp per unit traded. This check remains separate from the 24-date estimates.

**21 December 2026.** The frozen primary model consumed public market data in a ten-minute [read-only integration check](../evidence/shadow.json). It scored four sides per scheduled second. Of 600 scheduled ticks, 597 produced timely results and three were suppressed because a best quote was stale. The 95th percentile from the scheduled boundary to the decision was **18.751 ms** among scored ticks. This includes scheduling and local processing, and excludes order routing. No orders were sent and no fills or P&L were inferred.

The live adapters consume snapshots and aggregated trade messages that differ from the historical feed. The test verifies message handling, shared features, the Rust probability stream and freshness checks. It provides no forward evidence of profitability.

[Reproduce the study](reproduction.md) · [Inspect the main estimates](../evidence/summary.json) · [Inspect the supplementary estimates](../evidence/risk.json)
