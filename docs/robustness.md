# What did the model buy?

The [five-input model](positioning.md) earned 109.66 USDT more than the original 28-day rule on 100,000 USDT. It spent **203.67 less on execution** and earned **94.01 less before costs**. Those numbers describe 1 January 2025 to 30 November 2026. The model was a diagnostic selected after inspecting the results. The tests below hold its forecasts fixed.

## Would a simpler rule save as much?

I ran three additional controls after seeing the reduction in turnover. One discounts every quarterly score by 20%, the same reduction used in the learning model. A second reviews discretionary switches on Mondays only. The third does both. Contract eligibility, compulsory rolls, actual fees, adverse slippage and spot positions stay fixed. None of the three controls requires a fit.

| Hedge | Switches | Costs, USDT | Net | Jan–Nov 2026, pp | Net at 5% participation |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original 28-day funding | 26 | 935.53 | 3.645% | 0.786 | 3.635% |
| Discounted scores | 22 | 815.22 | 3.256% | 0.686 | 3.252% |
| Monday reviews | 22 | 831.04 | 3.578% | 0.730 | 3.581% |
| Both changes | 20 | 771.32 | 3.362% | 0.556 | 3.362% |
| Five-input model | 19 | 731.86 | 3.755% | 0.886 | 3.736% |

The first four numeric columns use the original hourly reference prices. The last column repeats each account with orders sized from the preceding minute. The combined rule switched just once more than the model but finished 0.393 percentage points behind it at hourly prices. The strongest simple comparator remains the original.

**Cost sensitivity matters.** Holding the hourly trades fixed and halving each recorded charge cuts the lead to **7.83 USDT**. At 46.16% of the original fees and slippage the two books break even against each other. This is a proportional rebate on recorded charges. A different fee schedule could also change the decisions themselves.

[Control definitions](../turnover_check.py) · [Costs and calendar results](../evidence/turnover.json)

## What was executable under a volume limit?

Both strategies submit the original parent quantities. At the start of a new parent the first minute is observation only. Each subsequent order uses a fraction of the previous minute's volume on each leg, rounded down to 0.001 units. The replay clips paired fills to the same fraction of the next minute's volume. Any remainder waits for another attempt. We stop at the next parent order, contract expiry, the end of the test or 120 hours, whichever comes first.

| Cap per leg | Model net | Rule net | Model gap, pp | 2026 gap, pp |
| --- | ---: | ---: | ---: | ---: |
| 1.00% | Incomplete | Incomplete | — | — |
| 1.25% | 3.742% | Incomplete | — | — |
| 4.75% | 3.738% | 3.635% | +0.104 | +0.092 |
| 5.00% | 3.736% | 3.635% | +0.101 | +0.091 |
| 10.00% | 3.720% | 3.641% | +0.078 | +0.067 |
| 5.00%, adverse prints | 3.228% | 3.017% | +0.211 | +0.172 |

The grid covers 0.25% to 5% in quarter-point steps and 7.5%, 10%, 15% and 20%. **1.25% versus 4.75%** are the lowest tested caps at which all orders finished. Under the earlier same-minute sizing assumption they were 0.50% and 1.50%. Discrete order sizes and sparse prints influence these thresholds. They apply to this account size and schedule only.

At 5% the model completed 33 parent orders in 2,310 matched fills. Median completion took 91 minutes and the slowest order took 845. The rule needed 4,554 matched fills for 40 parents, with a median of 237 minutes and a maximum of 5,254. A simpler Monday schedule with discounted scores had a shorter maximum of 834 minutes, despite a lower return.

The table starts final liquidation at 01:00 UTC on 30 November. Waiting until 23:00 leaves the original rule unfinished at 5%. The standard price is minute VWAP with fees and slippage on both legs. Adverse pricing takes the high when buying and the low when selling, with the same charges. Fills assume simultaneous matching. Public bars cannot establish queue priority, leg risk or the market impact of an order. A completed simulation is only a feasibility check.

[Capacity replay](../participation.py) · [All 24 caps under both sizing assumptions](../evidence/participation.json) · [Fill mechanics](../delivery_minutes.py)

## How much did model selection matter?

Only **one of 20** published linear ML variants beat the original rule over the 699 days. The [preselected positioning model](positioning-design.md) lagged by 1.338 points. The five-input diagnostic led by 0.110 points. Excluding May 2025 changes its lead to a loss of 0.137 points. The January 2026 restart retains 0.070 points of excess. A 56-day paired block interval for the full comparison spans −0.532 to +0.787 points.

I aligned 23 monthly differences from the four model families, subtracted each variant's own mean and resampled identical circular blocks across all 20 columns. Each row below uses 20,000 draws under a joint zero-mean null. The first column of probabilities asks how often this one centred model reached its observed total. The second asks how often the best of 20 reached that same total.

| Months per block | Single model | Maximum across 20 |
| ---: | ---: | ---: |
| 1 | 0.388 | 0.924 |
| 2 | 0.357 | 0.915 |
| 3 | 0.343 | 0.915 |
| 6 | 0.331 | 0.904 |

The correction keeps dependence across strategies. It covers only the published variants in this comparison and has just 23 monthly observations. These are descriptive checks on selection risk. Neither the original comparison nor the adjusted one supports a reliable profit advantage.

[Resampling code](../selection_check.py) · [Every variant and monthly omission](../evidence/selection.json)

## What changed in December?

Through 20 December 2026 the continuing account returned **3.773% versus 3.674%** across 719 days. Contributions from 1 January through 20 December 2026 were **0.904 versus 0.814 points** of starting capital. Extending the terminal date replaces the earlier liquidation. Starting both accounts from cash on 1 December produced identical trades and **−0.055%** in each. The December prices had already been used in the earlier contract experiment.

The [inverse tests](positioning-transfer.md) used different contracts on the same calendar. One portfolio led and the other lost. I would keep the original funding rule as the return benchmark and test the model prospectively as a way to reduce execution demands.

[Extension code](../positioning_extra.py) · [Full and restarted accounts](../evidence/positioning_extra.json) · [Reproduce the studies](reproduction.md)
