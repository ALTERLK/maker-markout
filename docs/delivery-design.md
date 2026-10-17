# Choosing a hedge without changing the spot position

The [first carry test](carry.md) missed the passive hedge by 676.53 USDT. Trading the two legs together accounted for 481.63 USDT of that gap in extra fees and slippage. The next question is whether it pays to replace **only the short contract** when a quarterly future offers more premium than the funding a perpetual might collect.

## Test fixed before reading the later delivery prices

The primary comparison runs from 1 January 2025 to 30 November 2026, inclusive. The original spot, perpetual and funding history and the passive result were already known. The quarterly contract outcomes in this interval have been set aside. This is an out-of-time fit and a new-instrument test on reused calendar dates. That distinction limits any claim of independent confirmation.

I will count the improvement as economically material if the closed book beats the perpetual benchmark by **at least 0.50 percentage points** of starting equity over the whole period and the difference remains positive with an extra hour of delay and higher slippage. That is a 500 USDT improvement on this account. A separate 95% interval measures uncertainty. The threshold alone says nothing about statistical significance.

The [development record](../evidence/delivery_design.json) fixes one policy, `average_ridge`. The [runner](../delivery_evaluate.py) compares it with a permanent perpetual, mechanical quarterly rolls and funding heuristics. Differences against the perpetual measure the full change in hedge policy. Differences against quarterly rules provide a stricter check on the value of timing. No other variant replaces the chosen rule if it loses.

A second check will use the next 20 UTC dates, 1–20 December 2026. Report both the change in a continuous account and a separate start from cash. Twenty days are too short to validate a 56-day forecast.

## What the model sees

At midnight UTC each sleeve knows the preceding completed bars and funding settlements strictly before that midnight. Use BTCUSDT and ETHUSDT on one venue. [Linear quarterly contracts](https://www.binance.com/en-AE/support/faq/detail/3ae441db4ae740e19af3fe9228eb6619) share the underlying unit of the corresponding perpetual. A dated short earns a change in basis and receives no periodic funding.

The [archive inventory](../evidence/delivery_development_files.json) starts in January 2021. Null entries indicate absent monthly archives. The [chain](../delivery_panel.py) requires trades in at least 18 of the last 24 completed hours, including the most recent hour, and at least 1 million USDT of approximate daily turnover. It excludes the malformed listing bar on BTCUSDT_210326 at 08:00 UTC on 3 February 2021. No post-expiry prints qualify. A contract must have more than five calendar days left. This avoids reliance on settlement prices or [delivery-day trading restrictions](https://www.binance.com/en/support/announcement/detail/fcd1b50824c04192b80091599c452ee8).

The two pooled regressions answer different questions.

1. **What funding would the short give up?** The [funding model](../delivery_model.py) predicts 56 days of dollar funding for a constant unit, in daily basis points of entry spot. Inputs are the asset flag, trailing 7-, 28- and 91-day funding, the seven-day perpetual discount and signed flow, and 28-day spot return and realised volatility. Subtract forecast funding times remaining days from the median futures-minus-perpetual spread over the past 24 hours. This is a convergence estimate that extrapolates the daily forecast.
2. **What if the spread moves before maturity?** The [relative model](../delivery_spread.py) estimates the change in the sellable spread less foregone funding over the shorter of 56 days and the time to the five-day roll. It adds the spread per day to expiry, time to expiry and the difference from realised 28-day funding. Convert its daily estimate back to basis points over that horizon.

The score averages both estimates in basis points. The horizons differ, so the result ranks hedges and does not estimate the return of a fixed holding period. The perpetual has score zero. At each mandatory trade debit two one-way costs from each candidate score. For a voluntary switch the winning margin must exceed the cost of crossing out and back on both shorts. With base costs this means 34 bp between perpetual and delivery or 40 bp between deliveries.

Refit on the first UTC day of each month. A label ending at 01:00 UTC must finish at least 47 hours before refitting. Both fits use training-only standardisation, a 365-day weight half-life and ridge penalty equal to half the sum of the training weights. Clip training targets to [−6, 9] bp per day. Realised P&L remains uncapped.

## How I selected the rule

The development comparison ran from January 2023 through December 2024. I inspected the results while developing the alternatives. This was exploratory research. All 21 learned candidates and 12 controls appear in the record, including attempts to suppress turnover by trading weekly or holding until the roll. Seven policies each use ridge, shallow extremely randomised trees or their equal blend. I required at least eight switches across both sleeves and positive base excess on each asset. For survivors, I took the smaller of base and adverse excess, then charged half the additional marked drawdown in USDT.

| Development rule | Net return | Adverse net | Switches | Mark drawdown |
| --- | ---: | ---: | ---: | ---: |
| average ridge | 7.79% | 7.56% | 15 | 1.28% |
| ridge | 7.93% | 7.28% | 40 | 1.53% |
| cap ridge | 7.33% | 7.08% | 13 | 1.29% |
| average blend | 7.26% | 7.04% | 9 | 1.29% |
| trees | 7.48% | 6.82% | 39 | 2.02% |
| perpetual | 6.72% | 6.66% | 0 | 0.74% |
| near | 4.19% | 3.76% | 20 | 1.14% |
| longest | 2.85% | 2.40% | 22 | 3.02% |
| average trailing28 | 3.90% | 3.43% | 22 | 1.38% |
| average trailing91 | 4.93% | 4.42% | 28 | 1.58% |

The chosen rule beat the base perpetual by 1,067.49 USDT. It lagged by 297.88 in 2023 and led by 1,365.37 in 2024. Removing the best month turns the gap into a **940.42 USDT loss**. That concentration matters more than a high in-sample score.

## Accounting and falsification

- Fund two 50,000 USDT sleeves with no borrowing or idle yield. Reproduce the [old passive book](carry-design.md) in parallel. Its 30% spot target, 20–40% band and 0.001 base-unit grid determine identical quantities for every rule. Never increase exposure to reach a return target.
- Apply the same 01:00 UTC execution clock, with the incumbent earning or paying midnight funding. A switch buys the old short and sells the new one. Net changes only within the same instrument. The terminal 23:00 UTC trade closes both legs. Fail if inventory survives or collateral falls below 10% at an hourly mark high. Record both trade-close and mark-close drawdowns.
- Charge 10 bp on spot and 5 bp on every futures trade, plus 2 bp adverse slippage on spot and perpetuals and **5 bp on deliveries**. Fees apply to the slipped values. These are assumptions, with no fee promotions or rebates. An unavailable leg blocks the whole trade. Hourly opening prints need not be simultaneous.
- Roll controls choose the nearest or farthest eligible future at entry and each mandatory roll. A third control rolls whenever a longer eligible tenor appears. Repeat the score with 28- and 91-day historical funding and a proportional run-off of the current premium. Also report the two ridge components in isolation.
- Reprice unchanged signals at higher costs and a later fill. The adverse case adds one hour and uses 5 bp on spot and perpetuals and 10 bp on quarterly contracts. The severe case doubles fees and uses 10 and 20 bp respectively with the same delay. Check simultaneous minute pricing separately.
- Compare daily P&L on the same calendar. Use 10,000 paired circular block draws with lengths of 28, 56 and 91 days, both calendar subperiods and the result excluding the best relative month. Overlapping outcomes and a limited number of expiries restrict statistical power.

### Reproduce development

With the dependencies in the [reproduction guide](reproduction.md) and one OpenMP and BLAS thread, run the following from the repository root. The default commands verify the published fingerprints and result. They do not overwrite them.

```bash
python archives.py --subset development
python delivery_archives.py --subset development
python delivery_design.py
```
