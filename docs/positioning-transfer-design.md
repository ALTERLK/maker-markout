# Does the five-input correction work with coin collateral?

I chose the [positioning-only correction](positioning.md) after reading the linear results. It was a diagnostic in that comparison. This is a transfer check, designed before obtaining the positioning files for eight other underlying assets. I already know the performance of the previous strategies on these dates. BTC and ETH share their positioning inputs with the linear test.

## Fixed tests

Run two separate 100,000 USDT accounts over the same 699 days. The first holds BTC and ETH. The second holds all eight assets in the [previous inverse basket](inverse.md), with equal sleeves. The coins are BNB, ADA, LINK, BCH, XRP, DOT, LTC and SOL. The original inverse universe was defined from historical listings and has selection risk. The results cannot represent the full crypto market.

Each month, fit only on matured BTC and ETH **linear** outcomes. Keep the [three review intervals, shrinkage and feature delay](positioning-design.md). Apply the same five coefficients per horizon and training transformations to each inverse opportunity. The new inputs use the corresponding symbol's USDT positioning record. The prior and scale use that contract's historical inverse funding converted to spot value, with the 28-day mean clipped at ±9 bp/day as in the existing inverse baseline. The 17 bp prior bound and 20% forecast reduction stay unchanged. No inverse return is used for training. The execution layer uses the published inverse fees, liquidity limits and conversion rules.

Compare against each panel's own 28-day rule. It earned **3.714384% on BTC and ETH** and **2.549626% on the other eight assets**. Reconcile the original controls before interpreting any gap. Require at least 0.50 percentage points of excess, positive 2026 excess and a lead under doubled fees and slippage with one extra hour of delay, separately for each account. Report all outcomes, incomplete cases, month-level contributions and block intervals. Treat a failure on either panel as evidence against general transfer.

[Transfer implementation](../positioning_transfer.py) · [Existing coin wallet](../inverse_book.py) · [Data preparation](reproduction.md)

```bash
python positioning_transfer.py --fetch
python positioning_transfer.py
```
