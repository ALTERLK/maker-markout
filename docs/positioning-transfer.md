# The smaller model did not travel consistently

The same five-input correction finished **0.131 percentage points ahead** of the 28-day rule on eight other assets but **0.682 points behind** on BTC and ETH inverse contracts. Both comparisons fell short of the 0.50-point hurdle in the [transfer protocol](https://github.com/ALTERLK/maker-markout/blob/25bbb89d25294afea5459e366fc434efd5fb2714/docs/positioning-transfer-design.md).

## Results after fees, adverse slippage and liquidation

Each account starts with 100,000 USDT, allocates 30% to matched exposure and pays for collateral conversions. Spread and funding P&L settle in coins. I mark the wallet in USDT and assume parity between USD and USDT. Orders consume at most the stated percentage of each leg's hourly volume. A partial roll leaves the unfilled short in its prior contract until the replacement can trade. [Wallet accounting](../inverse_book.py)

| Inverse account | Execution | Model | 28-day rule | Gap, pp | 2026 gap, pp |
| --- | --- | ---: | ---: | ---: | ---: |
| BTC and ETH | 5% of volume | 3.032% | 3.714% | −0.682 | −0.212 |
| BTC and ETH | One hour later | 3.061% | 3.792% | −0.731 | −0.189 |
| BTC and ETH | 1% of volume | 3.033% | 3.701% | −0.669 | −0.199 |
| BTC and ETH | Delay, double costs | 2.486% | 3.038% | −0.553 | −0.140 |
| Other eight | 5% of volume | 2.681% | 2.550% | +0.131 | +0.026 |
| Other eight | One hour later | 2.757% | 2.586% | +0.170 | +0.024 |
| Other eight | 1% of volume | 2.704% | 2.581% | +0.123 | +0.029 |
| Other eight | Delay, double costs | 2.407% | 2.216% | +0.191 | +0.048 |

Each net return covers the same 699 days from 1 January 2025 to 30 November 2026. The last column isolates the difference contributed in January–November 2026 without restarting the account. The [linear contract test](positioning.md) has its own portfolio, execution conventions and 28-day comparator. Do not combine the returns.

## Sources of the difference

- In the two-asset account the correction lost 453.18 USDT on BTC and 228.92 on ETH relative to the original rule. Five fewer switches saved 176.45 USDT in fees and slippage. The drop of 883.32 USDT in basis and conversion P&L was too large. The 56-day paired interval for net excess was −1.397 to −0.006 points.
- In the eight-asset account, 103.27 of the 131.50 USDT lead came from XRP. The model led in four assets, lost in two and tied in two. BCH had no eligible quarterly observation. DOT had one. Their sleeves stay in the comparison. A 56-day paired interval spans −0.116 to +0.409 points.
- The model reduced marked drawdown from 0.266% to 0.175% on the two-asset book and from 0.555% to 0.530% on the eight-asset book. The result on risk and the result on net profit point to different uses of the signal. Neither panel establishes a repeatable profit improvement.

## Independence and coverage

All 23 monthly models used BTC and ETH linear outcomes only. The inverse features retain their own funding and maturity. I converted the linear signal to a **relative hedge score**, leaving fills, positions, settlement and liquidation to the inverse simulator. Every original 28-day, longest and perpetual control must match its earlier record exactly before the comparison can complete.

The 5,816 new daily positioning archives contained 1,674,984 observations across BNB, ADA, LINK, BCH, XRP, DOT, LTC and SOL. The lagged inputs were present for all 847 eligible contract decisions in those assets and all 2,511 on BTC and ETH. The eight assets supplied new positioning observations. Market dates and prior aggregate returns were already known. No independent time sample or live performance is implied.

[Results by month and asset](../evidence/positioning_transfer.json) · [Source fingerprints](../evidence/positioning_other_files.json) · [Transfer code](../positioning_transfer.py) · [Reproduction](reproduction.md)
