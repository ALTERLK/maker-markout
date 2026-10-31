# Maker Markout

[![Research checks](https://github.com/ALTERLK/maker-markout/actions/workflows/checks.yml/badge.svg)](https://github.com/ALTERLK/maker-markout/actions/workflows/checks.yml)

**When does a forecast earn its trading costs?** I tested two decisions in crypto markets. A spot holder can switch the short contract used to hedge inventory. A market maker can decline a risky fill. The Python and Rust replays track what each decision did to execution, exposure and net P&L.

[Hedge results](docs/positioning.md) · [Execution and model selection](docs/robustness.md) · [Inverse futures](docs/positioning-transfer.md) · [Adverse selection](docs/findings.md) · [Reproduction](docs/reproduction.md)

| Research question | Finding |
| --- | --- |
| Did a forecast beat 28-day funding? | The preselected model lost. A five-input diagnostic returned **3.755% versus 3.645%** after costs in 699 days. The small lead came from seven fewer switches and was sensitive to the cost assumptions. |
| What changed for execution? | At 5% of volume per leg, median completion fell from **237 to 91 minutes**. Across 24 tested caps, the smallest allowing every order to finish was **1.25% versus 4.75%**. |
| Did the result transfer? | The same fit led by 0.131 percentage points on eight other inverse markets and lagged by 0.682 points on BTC and ETH inverse futures. |
| Which BTC fills were most vulnerable? | The highest-risk decile captured **36.2%** of five-second losses of at least 5 bp. ROC AUC reached **0.759** on 767,524 simulated fills across six walk-forward folds and **0.751** on a separate date. |

Returns are cumulative historical simulations after fees, adverse slippage and liquidation. The public feed check is read-only. There is no order interface.

## When to change the short contract

Each strategy held the same BTC and ETH spot quantities on a 100,000 USDT account from 1 January 2025 to 30 November 2026. The benchmark chooses between perpetuals and quarterly futures using 28 days of realised funding and the current premium. The model estimates how much a switch is worth when the trader can also wait. Monthly ridge fits use only completed training outcomes. The [five-input version](docs/positioning-design.md) adjusts a bounded funding estimate with lagged changes in open interest and long/short ratios.

![Cumulative performance against the original 28-day hedge, with the trading cost and gross P&L differences](docs/switches.svg)

The exploratory variant paid **203.67 USDT less** in fees and slippage but gave up **94.01 USDT** in gross P&L. Of the 0.110-point net lead, 0.100 came from January–November 2026. With orders sized from prior-minute volume and matched at no more than 5% per leg, the lead was 0.101 points. Three simpler ways to slow the rule also cut costs but failed to improve its return. [Execution assumptions and results](docs/robustness.md)

**I would keep the original rule as the benchmark.** The [preselected model](docs/positioning.md) earned 2.308%. Only one of 20 published ML variants led, and its paired 56-day block interval ran from −0.532 to +0.787 points. The 0.50-point economic threshold was missed. Model development reused the same market dates. No live or independent profit record is implied.

## Does it travel to coin collateral?

I transferred the five-input correction to ten inverse futures markets without using inverse outcomes for training. The simulator charges for collateral conversion, tracks the wallet in coins and leaves the previous short in place through partial rolls. The model returned **2.681% versus 2.550%** on eight assets. XRP accounted for 103.27 of the 131.50 USDT lead. On BTC and ETH it returned **3.032% versus 3.714%**. [Transfer evidence](docs/positioning-transfer.md)

The [original linear test](docs/delivery.md) and [earlier inverse transfer](docs/inverse-transfer.md) both beat perpetual hedges. Including the 28-day rule in each comparison changed the interpretation. The [initial carry study](docs/carry.md) also explains why I held the spot path fixed in later tests.

## Predicting adverse fills

I aligned exchange and observation clocks for 294,368,067 BTC order-book, trade and derivatives updates from Binance Futures and Bybit. A gradient-boosted classifier ranked five-second tail risk. Mean ROC AUC across 48 venue-days rose from 0.695 for a volatility control to 0.730 for the full model. The second venue added only 0.0019 over local features.

![Tail frequency rises with predicted risk across simulated BTC fills](docs/tail-risk.svg)

A separate 1 bp filter reduced adverse fills to 44.61% from 45.48% for a matched control, with a reduction on all 24 test dates. Inventory spent longer at the cap. The filtered at-touch policy lost 2.115 bp per unit of maker turnover after a 1 bp maker fee. The [execution sensitivity](docs/execution.svg) shows why I rejected that rule.

**Rust parity.** Rust reproduced 8,285,316 Python quote decisions. A ten-minute [public WebSocket check](evidence/shadow.json) finished 597 of 600 cycles within 100 ms. Stale quotes suppressed the other three. The 18.8 ms p95 is the time from the scheduled tick to local output. Exchange round-trip latency was outside the test.

## Quoting further from the touch

The wider rule trains on the value of a fill **after its planned exit**. It restricts each venue to one lot of inventory, rests at a fixed distance, then tries to exit at the old touch before crossing on timeout. Sufficient trades must penetrate the quoted price. Sparse monthly dates cannot establish continuous trading performance.

Across **812,942,389 source rows**, the replay covered BTC, ETH, SOL and XRP on two venues. The 12 bp offset on ETH produced 270 round trips. After inspecting the ETH grid I fixed a wider 24 bp rule for a separate two-contract check. The net outcome was −3.87 bp on SOL and −9.54 bp on XRP. The [transfer analysis](docs/transfer.md) reports every setting, higher costs and a paired date bootstrap. I would reject a single quote distance across contracts.

## Check the numbers

Python 3.12 alone can verify the published aggregates, compare the rule with the recorded selection, recompute the paired instrument bootstrap and rebuild the figures. No credentials or downloads are required for the offline audit.

```bash
python verify.py
python figures.py --check
```

For replay tests and cross-language inference checks, use the pinned Python packages and Rust 1.91.1.

```bash
python -m pip install -r requirements.txt
cargo build --release --locked
cargo test --locked
python -m unittest discover -s tests -v
python verify.py --bootstrap
```

The [reproduction guide](docs/reproduction.md) covers source downloads and refitting. The public tree includes code, methods, fingerprints and aggregate evidence. Raw exchange feeds, per-order records, fitted estimators and individual predictions remain local.

## Research record

| Question | Rule before evaluation | Evidence |
| --- | --- | --- |
| Does an estimated switch value reduce costs? | [Positioning design](https://github.com/ALTERLK/maker-markout/commit/72d6d5b9d4bbfbbc1dad40139e54ac33436ddb10) | [Main and diagnostic models](docs/positioning.md) · [Selection checks](docs/robustness.md) |
| Does that correction transfer to inverse contracts? | [Ten-market comparison](https://github.com/ALTERLK/maker-markout/commit/25bbb89d25294afea5459e366fc434efd5fb2714) | [Both portfolios](docs/positioning-transfer.md) |
| Does another venue improve the funding estimate? | [Reference curve](https://github.com/ALTERLK/maker-markout/commit/039f1733d279fb06adc3ba20391137103073df9d) | [Cross-venue results](docs/reference.md) |
| Does predicting residual carry help? | [Residual design](https://github.com/ALTERLK/maker-markout/commit/630d823b8b94388a0280cd79518e08380531faeb) | [Shorter horizons](docs/adaptive.md) |
| Does switching just the hedge help? | [Linear specification](https://github.com/ALTERLK/maker-markout/commit/9c6a3f614aa417e45485b98aa5dd9ec1c200a19c) | [Attribution and liquidity](docs/delivery.md) |
| Can the policy avoid bad carry by holding cash? | [Eight-asset design](https://github.com/ALTERLK/maker-markout/commit/dca4b4fc46c3d50022c063cce67f7e9665e6b097) | [Coin collateral and costs](docs/inverse.md) |
| Can the model transfer without target labels? | [BTC and ETH holdout](https://github.com/ALTERLK/maker-markout/commit/59c90b4aec817ef65bbe2c1fcbf72047d679c7cb) | [Comparison with rolling rules](docs/inverse-transfer.md) |
| Could funding cover all trading costs? | [28-day model and cutoffs](https://github.com/ALTERLK/maker-markout/commit/733417d187cbcb0bdd332b9ecb427e5c634057ae) | [Return attribution and controls](docs/carry.md) |
| Would wider quotes improve ETH execution? | [BTC-trained rule](https://github.com/ALTERLK/maker-markout/commit/4f176a0a69008bc6c10bce213159dc5c5a5fe4c4) | [All 18 ETH settings](evidence/wide_eth.json) |
| Would the exploratory ETH result transfer? | [Two-instrument replication](https://github.com/ALTERLK/maker-markout/commit/368c9e6841028d5e48ab9fabc04eba33c82c3a19) | [Paired date estimates](evidence/replication.json) |

These are retrospective comparisons. The later work shares calendar dates with the first BTC study. Instrument transfer and post hoc execution checks do not provide a forward trading record.

Sources include [Binance public data](https://github.com/binance/binance-public-data), [Deribit market data](docs/reference-design.md) and [Tardis.dev first-of-month files](https://docs.tardis.dev/downloadable-csv-files). See the [Tardis definitions](https://docs.tardis.dev/downloadable-csv-files/data-types) and [provider terms](https://docs.tardis.dev/legal/terms-of-service).
