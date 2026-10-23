# Can the hedge model transfer to BTC and ETH?

The [rule fixed before this replay](https://github.com/ALTERLK/maker-markout/blob/59c90b4aec817ef65bbe2c1fcbf72047d679c7cb/docs/inverse-transfer-design.md) earned **3.257%** on a 100,000 USDT account, including idle cash and the cost of closing both sleeves. The perpetual hedge earned **2.344%**. Both assets contributed to the 912.95 USDT difference. A simple rule based on the past 28 days of funding earned **3.714%**. I would keep that rule in any further test.

[Monthly results and stress cases](../evidence/inverse_transfer.json) · [Settlement fingerprints](../evidence/inverse_transfer_rates.json) · [Archive fingerprints](../evidence/inverse_transfer_files.json) · [Source experiment](inverse.md)

![Net returns for the eight source assets and the two held-out inverse markets, highlighting each preselected rule](inverse.svg)

## What was held out

The [eight-asset study](inverse.md) found that trading in and out of cash cost more than it saved. Its chosen rule trailed perpetuals by 0.278 percentage points. I selected its direct, always-invested alternative for this follow-up **after seeing the eight-asset results**. This sequencing matters when interpreting the two panels.

I refit two ridge regressions each month using only the eight source assets. One predicts funding and one estimates a change in relative basis after allowing for lost funding. Their estimates share equal weight in the contract score. Labels must end at least 47 hours before each fit. The training counts and final label dates must match the source study. No BTC or ETH inverse outcome enters either fit, even in later months. The [tests](../tests/test_inverse.py) perturb target labels to verify that predictions stay fixed.

The signals still use each target's own past market observations. The calendar, spot markets and broad conditions overlap the [linear study](delivery.md). These are distinct contracts on familiar dates, 1 January 2025 to 30 November 2026. Each study starts with a separate account. Returns cannot be added.

## Results after trading costs

Each sleeve can hold 15,000 USD face. That means 150 BTC contracts in one sleeve and 1,500 ETH contracts in the other. The [wallet](../inverse_book.py) buys collateral at spot and accounts for coin-denominated fees, funding, realised futures P&L and residual conversions. Orders fill at hourly VWAP up to 5% of reported volume per leg. A partial roll keeps the old hedge on any unfilled quantity. Each trade pays 10 bp spot or 5 bp futures fees plus 2 bp spot, 3 bp perpetual or 7 bp quarterly slippage. All cases finished the five-day unwind.

| Policy | Net return | Max drawdown at hourly marks | Switches | 2025 gap | 2026 gap |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Direct ridge, preselected** | **3.257%** | **0.216%** | **10** | **+1.103 pp** | **−0.190 pp** |
| Perpetual | 2.344% | 0.251% | 0 | 0.000 pp | 0.000 pp |
| Nearest at mandatory roll | 2.484% | 0.233% | 14 | +0.431 pp | −0.291 pp |
| Farthest at mandatory roll | 3.042% | 0.231% | 12 | +0.988 pp | −0.291 pp |
| Longest available | 3.355% | 0.416% | 12 | +1.212 pp | −0.201 pp |
| 28-day funding | 3.714% | 0.266% | 19 | +1.152 pp | +0.218 pp |
| 91-day funding | 2.918% | 0.296% | 13 | +0.709 pp | −0.135 pp |
| Anchored ridge | 3.593% | 0.216% | 19 | +1.434 pp | −0.185 pp |
| Cash rule | 2.344% | 0.251% | 0 | 0.000 pp | 0.000 pp |

The last two columns measure contributions to the total difference from perpetuals on initial capital. The second calendar year ends in November. In this sample the cash rule stayed in perpetuals until the unwind.

**Where the difference came from.** The preselected rule gained 2,890.57 USDT in extra basis and currency P&L, gave up 1,648.68 in funding and paid 146.11 in extra fees and 182.84 in extra slippage. BTC contributed 442.61 and ETH 470.33. The cash flows are rounded separately. The two sleeves recorded 33 hours in total with unfilled targets, counting each sleeve separately. Funding and valuations used the positions actually held.

## How robust was the comparison?

| Execution assumption | Direct ridge | Perpetual | Gap | Longest | 28-day funding |
| --- | ---: | ---: | ---: | ---: | ---: |
| Base | 3.257% | 2.344% | +0.913 pp | 3.355% | 3.714% |
| One hour later | 3.370% | 2.339% | +1.031 pp | 3.344% | 3.792% |
| Double fees and slippage, one hour later | 2.925% | 2.215% | +0.710 pp | 2.780% | 3.038% |
| 1% participation | 3.218% | 2.344% | +0.874 pp | 3.354% | 3.701% |

The result cleared the 0.50 percentage point threshold over perpetuals and kept a positive difference under joint stress. Its 2026 contribution was negative. The 28-day control also had lower mean absolute funding error, 0.647 versus 0.681 bp per day on 1,286 matured targets.

Paired 95% block ranges for the net advantage over perpetuals were −0.463 to +2.590 points at 28 days, −0.710 to +2.937 at 56 days and −0.816 to +3.105 at 91 days. Against the 28-day rule the 56-day range was −1.252 to +0.273 points. All include zero. The paths share a venue and two correlated markets. Hourly VWAP cannot establish queue access, legging losses, intrahour margin safety or market impact. I would require fresh roll cycles with executable quotes before attributing any edge to the model.

## Reproduce

First build the [source panel](inverse.md). Then run the [transfer commands](inverse-transfer-design.md). The offline checks in [verify_hedges.py](../verify_hedges.py) reconcile the return tables, account balances and fit boundaries without downloading market data.
