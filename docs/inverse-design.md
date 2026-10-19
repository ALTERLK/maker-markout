# Can the hedge decision transfer to inverse futures?

The [BTC and ETH result](delivery.md) came from two switches. This test asks whether a related model can add value across a wider set of contracts. It uses coin collateral, a different payoff and an explicit option to hold cash. It is a separate portfolio, never an addition to the first account's return.

## What was known

The [June 2025 launch announcement](https://www.binance.com/en-AU/support/announcement/detail/b325289a041d497c8aa82a028d7ef49e) named ten inverse assets. Excluding BTC and ETH leaves **BNB, ADA, LINK, BCH, XRP, DOT, LTC and SOL**. All eight remain in the panel even if later deliveries are unavailable. Do not screen for availability at the end of the test. [Later listings](https://www.binance.com/en-AE/support/announcement/detail/cfadaba578ab465b906a9e063b12f26f) included fewer names.

I knew the market regime from the first experiment, and SOL and XRP also appear in short market-making replays. This test sets aside the eight inverse histories after December 2024. It does not create an independent macroeconomic cycle. The primary endpoint is the closed account's 699-day return relative to the same dollar face in each inverse perpetual. Require at least 0.50 percentage points of net improvement and a positive difference under joint stress. Compare against cash separately and report the strongest simple control. Do not replace the selected rule based on later results.

## Dollars, coins and liquidity

Start with 100,000 USDT. Assign 12,500 to each sleeve, with at most 375 contracts of 10 USD each and no borrowing. Assume USD and USDT parity. The underlying coin serves as collateral. [Inverse contract P&L](https://www.binance.com/en-AU/support/faq/detail/3a55a23768cb416fb404f06ffedde4b2) is paid in that coin.

For a short with face `D` entered at `F0`, purchase `D / F0` units of collateral. At price `F`, the short has earned `D × (1/F − 1/F0)` coins. The collateral and unrealised P&L therefore sum to `D / F`, worth `D × S / F` at spot `S`. A roll exchanges only the difference in required collateral. Both futures trades still incur fees and slippage. Account for dust, signed funding, fees in coins and the cash cost of converting the residual balance. Never apply a linear futures P&L formula to the inverse contract.

- Collect spot and inverse hourly archives. A four-day hole in August 2023 uses daily supplement files. Use the public COIN-M funding history for settlement times and signed rates. Include extra payments between eight-hour anchors. Check each archive and the canonical event sequence against the recorded digests.
- Build the eligible curve from the last 24 completed hours, requiring 18 active hours including the most recent one, at least 1 million USD of turnover and more than five calendar days to delivery. The trailing median premium is `10,000 × S × (1/P − 1/Q)` for perpetual price `P` and quarterly price `Q`.
- Decide at midnight UTC. Begin at 01:00. Assume pro rata hourly VWAP limited to 5% of volume on each leg. For inverse contracts use dollar face traded divided by base-coin turnover. Match partial rolls, carry the unfilled amount forward and transfer funding on the perpetual lots actually held.
- Charge 10 bp spot and 5 bp futures fees plus adverse slippage of 2 bp on spot, 3 bp on perpetuals and 7 bp on deliveries. Convert balances at a 20 USDT threshold, sweeping the remainder at exit. An opening fill must contain at least five contracts so that the collateral purchase can clear the conversion threshold. This addresses a funding failure in a development stress run with a single 10 USD fill.
- Start winding down all policies five calendar days before the sample ends. No invented print at expiry. Flag incomplete execution if volume is insufficient. Check hourly close collateral at 10% of the marked short liability. Intrahour margin, atomic matching, exact historical lot filters, liquidity impact and USD parity remain assumptions.

## How the forecast changes

The [signal engine](../inverse_model.py) keeps the two ridge horizons and funding inputs from the first study. It adds one indicator per asset, measures funding per dollar of inverse face and uses the inverse spread in both predictors and labels. Each monthly refit excludes labels that finish less than 47 hours before the refit. The weight half-life is 365 days. The ridge penalty is half the training weight. Training responses are clipped to [−6, 9] bp per day.

The anchored version predicts corrections to 28-day funding and to a constant-yield run-off of the term premium. The unanchored version predicts both targets directly. The relative score averages the convergence estimate and the finite-horizon estimate. Annualised yields are never added to portfolio returns.

I explored five decision rules per learned model and recorded the same decisions using 28- and 91-day funding instead of a learned predictor. There are four additional mechanical controls. [All 24 records](../evidence/inverse_design.json) include normal execution and a one-hour additional delay with fees and slippage doubled.

| Development rule | Base net | Joint stress | Peak drawdown | Exposure |
| --- | ---: | ---: | ---: | ---: |
| Selected reserve rule | 5.04% | 4.50% | 0.30% | 79.7% |
| Reserve without the prior | 4.94% | 4.47% | 0.36% | 77.9% |
| Protect without the prior | 5.08% | 4.65% | 0.51% | 99.3% |
| Switch on score alone | 4.24% | 3.45% | 0.46% | 99.3% |
| Always perpetual | 4.78% | 4.66% | 0.42% | 99.3% |
| Reserve with 28-day funding | 4.77% | 4.10% | 0.46% | 85.6% |
| Reserve with 91-day funding | 4.99% | 4.63% | 0.31% | 81.6% |
| Nearest expiry | 3.05% | 2.24% | 0.96% | 99.3% |
| Roll to longest tenor | 2.25% | 1.70% | 1.38% | 99.3% |

The ranking averages normal and stressed net P&L, then deducts the base marked drawdown in dollars and half the largest positive sleeve contribution to the gap. The highest-ranked learned candidate was **reserve/anchored**. Development spans 2023 and 2024, following a 2022 warm-up. Its 0.264-point lead turns into a 0.154-point deficit without BNB. It also trails the perpetual under joint stress. Neither the training exercise nor the choice of ranking is independent confirmation.

The selected rule compares 56 times the daily funding forecast plus the best positive relative score with a 40 bp round-trip allowance. Exit into cash below −40 bp and require at least +40 bp to re-enter. Prefer a perpetual at entry or roll if forecast funding is nonnegative. Otherwise apply the two-way hedge switching costs. This mixes horizons as a decision score. Refit coefficients each month while keeping these choices fixed. Report paired calendar blocks of 28, 56 and 91 days, each sleeve, each calendar year, a one-percent participation constraint and a delayed execution check.

## Rebuild the decision

```bash
python inverse_archives.py --subset development
python inverse.py design
```

The [download code](../inverse_archives.py), [panel checks](../inverse_panel.py), [wallet ledger](../inverse_book.py) and [evaluation runner](../inverse.py) contain the exact conventions. Downloads use public endpoints without keys. The archive inventory includes null values for absent candidate files.
