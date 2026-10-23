# The opening hedges accounted for the gain

![Net returns and the difference in cash flows relative to perpetuals](delivery.svg)

**Decision.** The BTC and ETH strategy cleared its pre-set hurdle against the original perpetual hedge. It did not establish a repeatable advantage over mechanical contract selection. I would keep the perpetual as a reference and collect more independent roll decisions before risking capital.

[Research design before the replay](https://github.com/ALTERLK/maker-markout/blob/9c6a3f614aa417e45485b98aa5dd9ec1c200a19c/docs/delivery-design.md) · [Results](../evidence/delivery.json) · [Ledger and timing tests](../evidence/delivery_checks.json) · [Execution](../evidence/delivery_minutes.json)

The [earlier strategy](carry.md) earned 1.54% by deciding whether to hold spot and a matching short perpetual. This experiment fixed the spot inventory to the original passive path and changed the hedge contract. Two monthly ridge regressions estimated the funding sacrificed and the value of closing the relative spread. Both used only matured labels. The formula was fixed before fetching the later quarterly histories. The underlying prices, perpetual returns and evaluation dates were already familiar.

## Return on the full 100,000 USDT

All returns cover 699 days from 1 January 2025 to 30 November 2026 inclusive, after fees, adverse slippage and final liquidation. Drawdown uses hourly closing marks. The base simulation prices each leg at its first print in the execution hour. That can overstate available liquidity.

| Hedge rule | Net return | Mark drawdown | Contract switches | Time in delivery |
| --- | ---: | ---: | ---: | ---: |
| Two ridge estimates | 3.343% | 0.456% | 2 | 9.8% |
| Always perpetual | 2.219% | 0.183% | 0 | 0.0% |
| Nearest at each mandatory roll | 2.340% | 0.351% | 14 | 100.0% |
| Farthest at each mandatory roll | 3.094% | 0.456% | 12 | 100.0% |
| Roll as soon as a longer tenor is eligible | 3.599% | 0.780% | 14 | 100.0% |
| Same two scores with 28-day funding | 3.645% | 0.474% | 26 | 65.9% |
| Same two scores with 91-day funding | 1.806% | 0.480% | 12 | 68.2% |
| Funding model only | 3.211% | 0.456% | 4 | 10.1% |
| Relative spread model only | 2.762% | 0.221% | 3 | 12.3% |

The learned rule led the original benchmark by 1,124.29 USDT. It lagged the longest-tenor roll by 256.18 USDT and the 28-day approximation by 301.94 USDT. The latter turned over 1.02 million USDT versus 275,186 for the model. The 28-day rate also forecast funding better. Its mean absolute error was 0.684 bp/day versus 0.968 for ridge over 1,286 matured asset dates.

| Cash-flow bridge, USDT | Learned | Perpetual | Effect on difference |
| --- | ---: | ---: | ---: |
| Signed funding | 2,108.69 | 2,433.11 | −324.42 |
| Change in basis | 1,501.18 | −7.93 | +1,509.11 |
| Trading fees | −191.86 | −162.78 | −29.08 |
| Slippage | −74.72 | −43.40 | −31.32 |
| **Net** | **3,343.29** | **2,219.00** | **+1,124.29** |

The [perpetual feed](carry.md) had 24 missing mark hours per asset, including three settlement references per asset. The simulator used the corresponding trade bar as a proxy. The selected hedge and perpetual control each recorded 48 position-hours with a proxy across both assets. Valuations and settlement prices remain approximations.

## Was the timing useful?

Both sleeves started short the June 2025 future. BTC switched to its perpetual in February and ETH in April. Each then held the perpetual through the end of the test. BTC contributed 400.25 USDT of incremental P&L and ETH contributed 724.04. Both were exposed to the same initial term structure.

- Removing the strongest month reduced the lead to 0.45 percentage points. Across calendar months there were three wins, one loss and 19 ties. All of the lead accrued in 2025.
- Keeping the first contract to the mandatory roll and then using perpetuals earned **3.45%**. This post hoc check attributes most of the gain to the opening allocation. The discretionary exits reduced it.
- I restarted both accounts on the first of each month, keeping the same final date. Three starts beat perpetuals, 19 tied and one lagged. The starts share future observations and are highly dependent.
- Paired 95% block ranges for the difference in percentage points were 0.002 to 2.808 at 28 days, 0.000 to 3.121 at 56 days and 0.000 to 3.215 at 91 days. Long blocks frequently omit both changes. A positive point estimate does not demonstrate statistical significance.

## What could have filled?

The baseline assumes 10 bp spot and 5 bp futures fees, with 2 bp slippage per spot and perpetual trade and 5 bp for a dated leg. Increasing slippage to 5 and 10 bp respectively and delaying execution an hour left **3.20% versus 2.16%**. With doubled fees, a one-hour delay and 10 and 20 bp slippage, the comparison was **2.84% versus 1.89%**. The same signal schedule was repriced throughout.

The largest dated parent in the model needed 6.60% of that contract's hourly volume. The longest-tenor roll needed 67.82%, and the 28-day approximation needed 95.55%. I therefore replayed the same parent decisions using **198 one-minute archives**, no queue priority and a cap on participation in both legs. A child fill counts only in a minute when both instruments traded. Partial fills retain the old hedge until matched. Funding follows actual simulated exposure across settlement boundaries.

| Minute replay, % net | Learned | Perpetual | Near | Far | Longest | 28-day |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 5% cap, original close | 3.332 | 2.231 | Incomplete | Incomplete | Incomplete | Incomplete |
| 5% cap, earlier close | 3.330 | 2.229 | 2.399 | 3.134 | 3.537 | 3.667 |
| 1% cap, earlier close | 3.321 | 2.219 | 2.398 | 3.130 | Incomplete | Incomplete |
| 10% cap, earlier close | 3.328 | 2.229 | 2.396 | 3.129 | 3.545 | 3.665 |
| 5% cap, adverse prints | 3.129 | 2.031 | 1.962 | 2.710 | 3.132 | 3.037 |
| 5% cap, higher slippage | 3.234 | 2.164 | 2.091 | 2.854 | 3.237 | 3.249 |

The original liquidation begins at 23:00 UTC. For the shared early-close checks all books start liquidating at 01:00 on the final date. A batch must fill before the next one, the calendar cutoff or 120 hours, whichever comes first. Unfinished paths have no realised return. The adverse-print row buys at the minute high and sells at the low, plus costs. The higher-slippage row uses the 5 and 10 bp assumptions.

At 5% participation with the original close, 16 learned orders became 174 matched fills. The longest ran 92 minutes. Trading at pro rata minute VWAP, atomic pairing and 0.001-unit partial fills are approximations. The replay does not establish queue access, instantaneous hedging, tick-level impact or historical order-filter compliance.

## New dates and reconciliation

The [20-day extension](../evidence/delivery_extension.json) adds 1–20 December 2026 without changing the rule. Starting with existing inventory, the change from the 30 November marked close to the final liquidation was −58.19 USDT versus −23.63 for the perpetual. Returning to cash at 30 November and opening new accounts on 1 December instead gave +6.18 versus −55.11 USDT over the 20 days. The different initial contract choices and terminal trading costs matter. The continuous 719-day returns were 3.327% and 2.237%. Twenty days cannot validate a 56-day forecast.

An [independent cash ledger](../delivery_checks.py) recomputed 1,207,872 pairs of hourly trade and mark valuations. All matched within 0.000001 USDT. Adding the new dates left all 2,652 prior contract scores unchanged within numerical tolerance, with identical pre-liquidation orders.

## Reproduce

Run the [development commands](delivery-design.md) first. The following commands use the same local cache. Source fingerprints cover public [exchange data](https://github.com/binance/binance-public-data) and canonical settlement times and rates from the [public funding endpoint](https://developers.binance.com/docs/derivatives/usds-margined-futures/market-data/rest-api/Get-Funding-Rate-History).

```bash
python archives.py --subset evaluation
python delivery_archives.py --subset evaluation
python delivery_evaluate.py
python archives.py --subset execution
python delivery_archives.py --subset execution
python delivery_minutes.py
python delivery_extension.py --fetch
python delivery_extension.py
python delivery_checks.py
```
