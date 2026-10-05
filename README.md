# Maker Markout

[![Research checks](https://github.com/ALTERLK/maker-markout/actions/workflows/checks.yml/badge.svg)](https://github.com/ALTERLK/maker-markout/actions/workflows/checks.yml)

**Can a market maker identify which passive BTC perpetual fills are likely to move against the quote?** I replayed Binance Futures and Bybit side by side, scored both sides before matching and followed the surviving quotes through an inventory and cash ledger.

The model ranked short-horizon risk. The economics ruled out deploying this quoting rule.

| Question | Out-of-sample result |
| --- | --- |
| Which fills face a loss of at least 5 bp after five seconds? | The highest risk decile contained **36.2%** of those losses. The event rate rose from 0.49% in the lowest decile to 13.79% in the highest. |
| Does the model add information beyond volatility? | Mean venue-day ROC AUC was **0.730 vs 0.695** for the volatility control. Pooled AUC was **0.759**, with **0.751** on a separate December date. |
| Does withholding quotes reduce routine adverse fills? | For a separate **1 bp** target, 44.61% of retained fills moved adversely vs 45.48% for a matched control. The gap was positive on **24 of 24** test dates. |
| Would I trade the rule? | **No.** The simulated policy lost 2.115 bp per unit of maker turnover at a 1 bp fee. It also spent more time at the inventory cap than passive quoting. |

![Tail frequency rises with predicted risk. Mean venue-day AUC exceeds the volatility control in each of six expanding windows.](docs/tail-risk.svg)

[Research note](docs/findings.md) · [Study design](docs/protocol.md) · [Reproduction guide](docs/reproduction.md) · [Aggregate results](evidence/summary.json) · [Tail study and extra date](evidence/risk.json)

## What runs here

- **Python research pipeline.** Align reconstructed best quotes, aggressive trades and derivatives updates by observation time. Train on earlier days only. The main panel contains 294,368,067 source rows across 36 paired first-of-month dates. Both venues always move through the six expanding windows together.
- **Rust replay and inference.** Replay post-only orders in fixed-point units. Export fitted trees from Python and score eligible quotes in Rust. The two implementations made identical threshold decisions on **8,285,316** held-out quote sides. Of the potential fills, **767,524** had fresh five-second labels.
- **Two separate models.** The primary 1 bp filter drives simulated quotes. A follow-up 5 bp classifier measures tail risk conditional on filling. Neither score estimates unconditional profit. The extra check on 1 December 2026 stays outside both headline samples.
- **Public-feed check.** A frozen primary model ran on read-only WebSocket streams for ten minutes. Of 600 scheduled ticks, 597 finished on time and 3 were suppressed for stale quotes. [Timing and counts](evidence/shadow.json) cover integration only. The project has no order interface.

## Check the numbers

Python 3.12 alone can verify the published counts, cash identities, fold boundaries, paired differences and figures. No API key or market-data download is needed for these checks.

```bash
python verify.py
python figures.py --check
```

To test the Rust executables against independent fixtures and recompute the date bootstrap, use a fresh Python environment and Rust 1.91.1.

```bash
python -m pip install -r requirements.txt
cargo build --release --locked
cargo test --locked
python -m unittest discover -s tests -v
python verify.py --bootstrap
```

[Rebuild from source data](docs/reproduction.md) to reproduce the fitted scores and pooled ROC curves. The repository contains code, documentation, file fingerprints and aggregate evidence. Raw observations, trained models, order traces and individual scores stay on the machine running the study.

## Execution matters

![The matched adverse-fill reduction persists with different entry latencies and a queue variant. All four simulated P&L estimates remain negative after fees.](docs/execution.svg)

The base matcher requires sufficient opposing trade volume strictly through the quoted price. This rule can overrepresent toxic fills. The queue variant adds a second path to execution but cannot recover actual queue priority. The dates are sparse, the fees are assumptions and the results describe simulations. There is no continuous equity curve or live trading record.

Market data come from the [public first-of-month files at Tardis.dev](https://docs.tardis.dev/downloadable-csv-files). See the [data definitions](https://docs.tardis.dev/downloadable-csv-files/data-types) and [provider terms](https://docs.tardis.dev/legal/terms-of-service).
