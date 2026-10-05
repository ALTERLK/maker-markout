# Study design

## Decision

At the start of each second, a passive BTC–USDT perpetual order can join the visible bid, join the visible ask, or abstain on either side. Estimate how often a potential execution loses at least **1 bp** to the prevailing midpoint **five seconds after the fill**. This is a conditional-on-fill classifier. A lower loss frequency needs a separate economic check because a rejected order can also remove a valuable fill.

## Panel and time split

- Use the first UTC day of each month from December 2023 to November 2026, both Binance Futures and Bybit. Selection follows [public file availability](https://docs.tardis.dev/downloadable-csv-files). No day is selected for volatility or realised performance.
- Use the first twelve dates for initial training. Evaluate six expanding folds of four dates each. The two venues stay together in every fold. Earlier evaluation dates can enter later training after their outcomes are fully observed. No random row split.
- Start after 60 seconds of history and stop ten seconds before midnight. Every observation, fill and label stays inside a single day. No position or rolling state survives a gap between samples.
- For each field, require the later of the exchange and collector timestamps to be strictly earlier than the decision. Use exchange timestamps for subsequent matching. Both clocks are imperfect. A collector timestamp is a historical observation boundary, not an estimate of a trader’s network latency.

## Primary simulation

Post 0.002 BTC per side at the last observed best price once per second. Use 100 ms entry latency and 750 ms resting time. Skip quotes older than two seconds. Reject orders that would cross the opposite best price on arrival. Count a fill at the limit only after cumulative opposing volume strictly through the price reaches the order size. Exclude trades exactly at arrival and expiry. There is no partial credit.

An adverse fill has a signed return from limit to future midpoint of at most −1 bp. Drop stale future marks from classification only. Keep such fills in the cash ledger. Alternative replays change latency to 25 or 250 ms, or allow trades at the limit after consuming the displayed queue and the hypothetical order. Hold the model and quote decisions fixed in these scenarios.

## Estimation and comparison

- Fit a logistic baseline on signed top-of-book imbalance, signed recent trade flow, spread and trailing volatility. Compare with histogram gradient boosting on a local feature set and on the full two-venue set. The full model is primary regardless of ranking. Use fixed parameters, no early stopping and no tuning on evaluation dates.
- Train only on simulated, labelled fills from preceding dates. Score every eligible side before applying the execution rule. Report ROC AUC, Brier score, average precision and actual quote retention. AUC measures ranking. A Brier score measures mean squared probability error.
- For each venue and model, set the exclusion threshold at the 80th percentile of scores over candidate quotes on the last three training dates. Keep the threshold fixed for the next four months. This is an in-sample threshold rule. Held-out retention is free to vary.
- Primary comparison is the adverse-fill share among retained executions against a passive two-sided baseline. Also compare with the expected result of keeping the same number of labelled fills uniformly within each venue, date, UTC hour and side. The latter is an ex-post diagnostic only.
- Bootstrap complete UTC dates 5,000 times with both venues together. Report percentile intervals for the change in adverse-fill share. The 24 out-of-sample dates are the sampling units. Millions of decision rows do not create millions of independent observations.

## Economic check

Apply a separate five-lot absolute inventory limit per venue before matching. Close residual positions at the opposite best quote at the end of each sample. Apply the latest visible pre-settlement funding estimate to carried inventory at intraday funding boundaries. Report maker costs at 0, 1 and 2 bp per fill, plus 5 bp on closing trades. These are scenario assumptions. Evaluate net cash P&L, turnover, inventory and drawdown. Do not annualise sparse dates or present hypothetical fills as live execution.

A filter merits further testing if its matched reduction in adverse fills is stable across dates and venues. A trading recommendation additionally requires evidence of net profitability after costs, realistic execution and forward testing. The research does not send orders.

## Supplementary checks

I added these checks after inspecting the primary results and before evaluating the extra date. The headline one-basis-point target, sample, thresholds and economic decision above stay unchanged.

1. **Tail severity.** Fit a separate classifier for a five-second loss of at least 5 bp on a simulated fill. Use the same six folds, tree settings and base execution rule. Compare with a nonlinear control that sees only 30-second realised volatility, venue and quote side, and a second model with all local variables. Report ROC AUC, average precision and Brier scores. Also check the score ordering inside each venue-day and show the two extremes of the pooled risk ranking. This is an exploratory prediction problem. No new quote policy is selected from it.
2. **An extra paired day.** Hold 1 December 2026 outside all development folds. Freeze the same last-fold models trained through 1 July 2026 and the primary thresholds. Score both venues once without updating the models, rebalancing thresholds or pooling the extra day into the original estimates. Report both targets, the matched primary effect and simulated economics even if any of them deteriorate. One day checks transport to a new sample. It cannot establish stability across all market regimes.
