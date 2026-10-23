# Maker Markout

[![Research checks](https://github.com/ALTERLK/maker-markout/actions/workflows/checks.yml/badge.svg)](https://github.com/ALTERLK/maker-markout/actions/workflows/checks.yml)

**When does a forecast earn its trading costs?** I tested two decisions in crypto markets. A market maker can decline a risky fill. A spot holder can change the short contract used to hedge inventory. The Python and Rust replays track what each decision did to fills, funding, exposure and final P&L.

[Hedge selection](docs/delivery.md) · [Inverse futures](docs/inverse-transfer.md) · [Adverse selection](docs/findings.md) · [Quote transfer](docs/transfer.md) · [Reproduce](docs/reproduction.md)

| Research question | Result |
| --- | --- |
| Can a change of hedge improve carry? | The BTC and ETH model earned **3.34% net** over 699 days, against **2.22%** with the same spot trades and perpetual shorts. At 5% of minute volume, the lead was **1.10 percentage points**. |
| Does the forecast transfer across instruments? | Trained on eight other assets, the model earned **3.26%** on BTC and ETH inverse futures. Perpetuals earned **2.34%** and a 28-day funding rule earned **3.71%**. |
| Which BTC fills are most vulnerable? | The highest-risk decile captured **36.2%** of five-second losses of at least 5 bp. ROC AUC reached **0.759** on 767,524 simulated fills across six walk-forward folds and **0.751** on a separate date. |
| Does safer quoting improve execution? | The filter reduced adverse fills on all 24 BTC test dates, but the book lost money. A wider quote setting that earned money on ETH failed to replicate on SOL and XRP. |

All returns are cumulative historical simulations after fees, adverse slippage and liquidation. Read-only feed checks measure local latency. The project has no order interface.

## Changing the short contract

The [first model](docs/carry.md) entered and exited both sides of a spot and perpetual position. It earned 1.54% against 2.22% for the passive hedge. Extra trading costs explained 481.63 USDT of the 676.53 USDT shortfall. In the next test I kept the same spot inventory as the passive hedge and let two ridge regressions choose between perpetuals and quarterly futures.

![Cumulative net return and incremental basis, funding, fees and slippage on 100,000 USDT](docs/delivery.svg)

Both sleeves opened short June 2025 futures. BTC moved back to perpetuals in February and ETH in April. Those opening positions account for the entire lead. **The strongest simple controls earned more.** Rolling to the longest eligible contract earned 3.60% and using trailing 28-day funding earned 3.65%. The model also had a larger drawdown than perpetuals, 0.46% against 0.18%.

The [execution replay](docs/delivery.md) split 16 orders into 174 paired fills at minute VWAP. With a common early exit, all six rules could finish at 5% participation and the two strongest controls still led. An [independent ledger](delivery_checks.py) reconciled 1,207,872 pairs of hourly trade and mark valuations.

## Transferring to coin collateral

The [eight-asset experiment](docs/inverse.md) charged for collateral conversions and modelled partial rolls in coin-margined contracts. The preselected rule could wait in cash. It lost to perpetuals, 1.69% versus 1.97%. I then fixed one always-invested alternative for a [test on two held-out contracts](docs/inverse-transfer.md). BTC and ETH inverse labels never entered either regression.

On these two assets the lead over perpetuals survived doubled fees and slippage with an extra hour of delay, **2.93% versus 2.22%**. The model gave up part of its lead in 2026. The 56-day paired block interval for the base difference ran from −0.71 to +2.94 points. Contracts changed across tests, but the same 699 calendar days recur. I would want fresh market cycles and executable quotes before relying on a model advantage.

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
| Does switching just the hedge help? | [Linear specification](https://github.com/ALTERLK/maker-markout/commit/9c6a3f614aa417e45485b98aa5dd9ec1c200a19c) | [Attribution and liquidity](docs/delivery.md) |
| Can the policy avoid bad carry by holding cash? | [Eight-asset design](https://github.com/ALTERLK/maker-markout/commit/dca4b4fc46c3d50022c063cce67f7e9665e6b097) | [Coin collateral and costs](docs/inverse.md) |
| Can the model transfer without target labels? | [BTC and ETH holdout](https://github.com/ALTERLK/maker-markout/commit/59c90b4aec817ef65bbe2c1fcbf72047d679c7cb) | [Comparison with rolling rules](docs/inverse-transfer.md) |
| Could funding cover all trading costs? | [28-day model and cutoffs](https://github.com/ALTERLK/maker-markout/commit/733417d187cbcb0bdd332b9ecb427e5c634057ae) | [Return attribution and controls](docs/carry.md) |
| Would wider quotes improve ETH execution? | [BTC-trained rule](https://github.com/ALTERLK/maker-markout/commit/4f176a0a69008bc6c10bce213159dc5c5a5fe4c4) | [All 18 ETH settings](evidence/wide_eth.json) |
| Would the exploratory ETH result transfer? | [Two-instrument replication](https://github.com/ALTERLK/maker-markout/commit/368c9e6841028d5e48ab9fabc04eba33c82c3a19) | [Paired date estimates](evidence/replication.json) |

These are retrospective comparisons. The later work shares calendar dates with the first BTC study. Instrument transfer and post hoc execution checks do not provide a forward trading record.

Sources include [Binance public data](https://github.com/binance/binance-public-data) and [Tardis.dev first-of-month files](https://docs.tardis.dev/downloadable-csv-files). See the [Tardis definitions](https://docs.tardis.dev/downloadable-csv-files/data-types) and [provider terms](https://docs.tardis.dev/legal/terms-of-service).
