# Cross-contract check on BTC and ETH inverse futures

**Question.** Does the always-invested ridge hedge generalise to two contracts whose outcomes never enter either fit? I chose the unanchored version after comparing the [eight-asset controls](inverse.md). It is a secondary result there. This test fixes it as the single reference before reading BTC and ETH inverse prices and funding. It mirrors the original linear study's two dollar-return forecasts and lets the book stay invested.

Both target spot histories and the broad market environment are familiar. They share dates, risk factors and a venue with earlier tests. This is a test of transfer across instruments. It cannot identify a new independent market cycle.

## Test conditions

1. Use the 699 UTC dates from 1 January 2025 to 30 November 2026 inclusive. Retain a 100,000 USDT account with equal sleeves. Each sleeve can carry 15,000 USD of hedged face. [Contract multipliers](https://www.binance.com/en-PH/support/faq/detail/85eac2bba0b342819122dc9bd4745e9b) are 100 USD for BTC and 10 USD for ETH. This corresponds to 150 and 1,500 contracts respectively. Both sleeves keep the same VWAP budget, spot conversions and five-day terminal window as in the [inverse design](inverse-design.md).
2. Fit each month exclusively on the same eight source assets, with the same cutoffs and weights as before. BTC and ETH target outcomes are excluded throughout, even after they mature. Their asset indicators take the equal-weight average of the eight training indicators. Each target's own past observations still supply its time-varying predictors.
3. Judge the reference against the inverse perpetual with the same capital, costs, participation limit and unwind. The threshold remains 0.50 percentage points net improvement plus a positive gap at twice the fees and slippage with one extra hour of delay. Compare with the mechanically rolled quarterly hedges, 28- and 91-day funding, the anchored predictor and the original cash policy. Keep their labels unchanged.
4. Report the two annual contributions, P&L by asset, paired 28-, 56- and 91-day block ranges and separate 1% participation and delay cases. Flag a missed liquidation deadline as incomplete. A decision based on this result alone cannot support capital allocation.

[Evaluation code](../inverse_transfer.py) · [Funding and spread regressions](../inverse_model.py) · [Wallet and transfer tests](../tests/test_inverse.py)

```bash
python inverse_archives.py --subset transfer
python inverse_transfer.py transfer
```

Run these after the source panel has been downloaded using the [inverse study](inverse.md). The fitting code verifies every training count and final eligible label date against the source experiment. A unit test changes synthetic target outcomes in the training period and checks that predictions do not move.
