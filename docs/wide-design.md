# Can distance pay for adverse selection?

The original BTC experiment measured markouts close to the touch. This extension changes both the entry and the exit. **The transfer test uses a 12 bp offset, 100 ms one-way delay and a strictly positive predicted value after costs.** BTC dates inform this choice. The next instrument is ETH, with no ETH fitting. All 18 settings stay in the release, including losing and inactive cases.

## Counterfactual fills

- Each venue can quote both sides once per UTC second after a 60-second warm-up. Use the last observed same-side touch. Move 6, 12 or 24 bp away from it and round outwards to a coarse 0.10 USDT price grid. Post only with a valid, uncrossed order at arrival. Entry lots are 0.002 BTC and 0.05 ETH.
- Hold the pair open for 750 ms after arrival. Require sufficient opposite prints strictly through the price and strictly inside the live interval. An exact touch, prints at arrival and prints at expiry do not count. Quote freshness is bounded at two seconds. Stay clear of the nominal eight-hour settlement boundary.
- A pair of opposite fills flattens at their two limits. For a single fill, submit a limit exit at the old touch one second after the original decision. Cross at the prevailing touch if already marketable, otherwise wait for penetration with sufficient volume. After 60 seconds pay to cross. Book a further 10 bp penalty for a stale timeout. Do not delete difficult exits.
- Block new quotes on that venue until one second after flattening. The second venue has a separate position limit. Entry and exit messages have the same assumed delay. Quote acknowledgements, cancellations and both fills are assumed known in time for the planned exit. There is no queue identifier or order-level proof of execution.

## Learning and selection

Each of six expanding windows uses BTC dates strictly earlier than the next block of four first-of-month days. Train an extremely randomised tree ensemble on the economic outcome of an isolated fill, clipped to ±50 bp for training only. The target includes a planned liquidation and its costs. Inputs are 37 side-oriented book, flow, derivatives and cross-venue fields plus the candidate distance. Scores neither depend on future fills nor compare the two sides after observing them.

For efficiency, the replay caches only quote sides that would have filled under the fixed matcher. This is equivalent to independently applying the same absolute score threshold before matching under three assumptions. An unfilled order has no cash or inventory effect, does not outlive the quote cycle and cannot affect the next market observation. Opposite sides can both execute. Selection and inventory constraints are applied again in decision order.

The controls accept every eligible side or retain predicted outcomes of at least −5 bp. The 250 ms setting uses the same 100 ms training labels. Each maker fill costs 2 bp plus 0.5 bp implementation drag. A taker exit costs 5 bp plus 1 bp adverse slippage on top of the crossing price. The cost stress doubles passive drag and triples crossing slippage. These are common research assumptions across venues. Limit prices themselves are never worsened.

## Transfer decision

In the [BTC design results](../evidence/wide_btc.json), the 12 bp positive filter produced 17 round trips on seven of 24 dates at the base latency. The 6 bp version produced just four trades. The 24 bp version lost money. These are development observations after comparing configurations. Sparse activity and outlier exposure make the point estimates fragile.

The [primary setting](../wide.py) is fixed before the ETH run. Compare it with all quotes at 12 bp, also reporting the 250 ms delay, cost stress, daily concentration and number of trading days. Profit per unit of one-way entry notional is not directly comparable with the first study's per-maker-turnover statistic or a portfolio return. Never annualise returns from these isolated dates.
