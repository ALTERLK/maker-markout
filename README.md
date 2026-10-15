# Maker Markout

[![Research checks](https://github.com/ALTERLK/maker-markout/actions/workflows/checks.yml/badge.svg)](https://github.com/ALTERLK/maker-markout/actions/workflows/checks.yml)

**When does a prediction pay for the trade?** I tested two decisions in digital asset markets. A market maker can decline a risky fill. A holder of spot can short a matching perpetual to collect funding. Each decision has a different execution cost and a different benchmark.

[Carry and execution](docs/carry.md) · [Adverse selection](docs/findings.md) · [Transfer across contracts](docs/transfer.md) · [Reproduce the studies](docs/reproduction.md)

| Decision | Result after testing |
| --- | --- |
| Which BTC fills are most vulnerable? | The highest-risk decile captured **36.2%** of five-second losses of at least 5 bp. ROC AUC reached **0.759** on 767,524 simulated fills across six walk-forward folds and **0.751** on a separate date. |
| When should the hedge be on? | The learned rule earned **+1.54% net** over 699 days on 100,000 USDT including collateral. The passive hedge earned **+2.22%**. Extra trading costs explain 71% of the shortfall. |
| How much volume would execution require? | Splitting 31 orders into 155 paired slices reduced peak spot participation from **17.33% to 3.47%** of reported minute volume. Repricing at minute VWAP plus costs left **+1.54%** in a post hoc check. |
| Can a BTC-trained filter transfer? | On ETH the filter cut net loss from **5.99 to 0.93 bp** per unit of entry notional. A profitable wider setting on ETH failed to replicate on SOL and XRP. |

All results below are historical simulations or read-only feed checks. The project has no order interface.

## Funding paid for the hedge

The BTC and ETH sleeves hold spot and short equal units of the corresponding linear perpetual. Monthly refits predict 28-day funding and basis P&L. The forecast determines when to enter or exit. Position limits, financing assumptions and fees apply equally to the controls.

![Monthly net return after fees and two-sided slippage, compared with trailing funding and passive carry.](docs/carry.svg)

The simulation charged 10 bp on spot, 5 bp on the perpetual and 2 bp of adverse slippage on **each leg at each trade**. It paid to close all positions. Net P&L was **1,542.47 USDT**. At 10 bp slippage per leg the book earned 0.96%. A combined funding haircut, delay and slippage stress left just 0.07%.

The model collected less funding and paid 481.63 USDT more in trading costs than the passive hedge. I would keep the lower-turnover benchmark. The [cash-flow audit](reconcile.py) independently reconstructed 469,728 hourly balances. [Monthly ledger](evidence/carry.json) · [Minute pricing](evidence/minute_stress.json) · [Sliced orders](evidence/slicing.json)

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
| Could funding cover all trading costs? | [28-day model and cutoffs](https://github.com/ALTERLK/maker-markout/commit/733417d187cbcb0bdd332b9ecb427e5c634057ae) | [Return attribution and controls](docs/carry.md) |
| Would wider quotes improve ETH execution? | [BTC-trained rule](https://github.com/ALTERLK/maker-markout/commit/4f176a0a69008bc6c10bce213159dc5c5a5fe4c4) | [All 18 ETH settings](evidence/wide_eth.json) |
| Would the exploratory ETH result transfer? | [Two-instrument replication](https://github.com/ALTERLK/maker-markout/commit/368c9e6841028d5e48ab9fabc04eba33c82c3a19) | [Paired date estimates](evidence/replication.json) |

These are retrospective comparisons. The later work shares calendar dates with the first BTC study. Instrument transfer and post hoc execution checks do not provide a forward trading record.

Sources include [Binance public data](https://github.com/binance/binance-public-data) and [Tardis.dev first-of-month files](https://docs.tardis.dev/downloadable-csv-files). See the [Tardis definitions](https://docs.tardis.dev/downloadable-csv-files/data-types) and [provider terms](https://docs.tardis.dev/legal/terms-of-service).
