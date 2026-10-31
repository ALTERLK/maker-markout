# Reproduction guide

Sections 1 and 2 cover all experiments. For the new hedge studies, run each row from left to right in the same environment and local cache. Start with the eight-asset row before the inverse transfer. The linear study runs separately.

| Study | Build the earlier panel | Run the later replay |
| --- | --- | --- |
| BTC and ETH linear futures | [Fit and select the rule](delivery-design.md) | [Evaluate, replay minute fills, append dates and reconcile](delivery.md) |
| Eight inverse assets | [Fit on coin-settled contracts](inverse-design.md) | [Evaluate the cash rule and controls](inverse.md) |
| Two held-out inverse assets | [Complete the eight-asset run](inverse.md) | [Run without BTC and ETH labels](inverse-transfer-design.md) and [check the results](inverse-transfer.md) |

Sections 3–5 cover the original at-touch study. Sections 6 and 7 cover the earlier carry, minute pricing and quote transfer experiments. Section 8 reproduces the 28-day comparisons, execution tests and positioning transfer.

## 1. Audit the published evidence

From the repository root, use Python 3.12. The standard library is enough for these two commands.

```bash
python verify.py
python figures.py --check
```

The first checks the input manifest against per-file digests recorded during ingestion, source row counts, training boundaries, venue pairing, execution counts, decile totals, matched differences, fees and cash reconciliation. It also runs [the hedge checks](../verify_hedges.py) on model selection, label cutoffs, settlement counts, monthly P&L and execution sensitivity. The second rebuilds the charts in memory and compares them to the checked-in files. Neither command reads individual ticks.

A full rerun is necessary to validate the upstream data itself and recover pooled ranking statistics from individual predictions. Pooled ROC AUC cannot be reconstructed by averaging the 48 venue-day AUCs.

## 2. Build the research environment

The reference run used CPython 3.12 on Windows x64, four OpenMP threads for training and a single BLAS thread. CI runs the offline checks on Linux. Use a 64-bit environment and a Rust 1.91.1 toolchain with Cargo, rustfmt and Clippy. Neither Rust executable depends on external crates.

```bash
python -m venv .venv
# Linux and macOS
source .venv/bin/activate
# On Windows PowerShell, use .\.venv\Scripts\Activate.ps1 instead
python -m pip install --only-binary=:all: -r requirements.txt
cargo fmt --all --check
cargo clippy --offline --locked --all-targets -- -D warnings
cargo test --offline --locked
cargo build --release --offline --locked
python -m unittest discover -s tests -v
python verify.py --bootstrap
```

The bootstrap option recomputes the main paired-date intervals using the [venue-day totals](../evidence/venue_days.json). Tests use synthetic inputs. They cover clock ties, future perturbations, stale data, position limits, cash flows, fold integrity, reference matching, stream parsing and numeric inference.

## 3. Reproduce the historical sample

Allow approximately 12 GB of free working space. The primary download is 4.19 GB compressed, plus 169 MB for the extra day. Python reads one venue-day at a time and holds training examples in memory. Run from the repository root in the active environment.

```bash
python acquire.py --jobs 3
python panel.py
python walk.py --threads 4
python evaluate.py
python acquire.py --holdout --jobs 2
python risk.py --threads 4
python verify.py --cache local --bootstrap
```

All historical and stream commands accept `--cache PATH`. Use the same directory throughout. The default is `local/`, which Git ignores. If a download fails, run the acquisition command again. It hashes previously downloaded files and refuses to mix data vintages. Use `panel.py --resume` only with the same code and files. To test ingestion on a single paired day, pass `--day 2023-12-01` to both `acquire.py` and `panel.py`. Training requires the entire primary sample.

[Public first-day files](https://docs.tardis.dev/downloadable-csv-files) are fetched directly from Tardis.dev. The [primary manifest](../evidence/inputs.json) and [additional manifest](../evidence/holdout_inputs.json) pin their relative paths, sizes and SHA-256 fingerprints. If a provider revises an archive, investigate the change before comparing estimates. Check the [data terms](https://docs.tardis.dev/legal/terms-of-service) before using or distributing any market data.

The original run and a repeat on the same host produced identical main summaries, daily aggregates and six exported model files. A second run of the supplementary analysis also reproduced its JSON. Parallel training, library builds or hardware can introduce small floating-point differences on other systems.

## 4. Trace a decision

| Stage | Implementation | Boundary |
| --- | --- | --- |
| Ingest | [acquire.py](../acquire.py), [features.py](../features.py) | Read selected columns, audit irregular timestamps, keep strictly observable features |
| Replay | [panel.py](../panel.py), [rust/main.rs](../rust/main.rs) | Exchange-time execution and five-second label creation, separate from features |
| Estimate | [walk.py](../walk.py), [bridge.py](../bridge.py) | Expanding training dates, venue thresholds and binary tree export |
| Infer | [rust/score.rs](../rust/score.rs) | Stream numeric feature rows and return probabilities for both sides |
| Account | [ledger.py](../ledger.py), [evaluate.py](../evaluate.py) | Reserve inventory before each fill, reconcile gross and net cash, resample paired dates |
| Challenge | [risk.py](../risk.py) | Tail model, volatility control and independent December check |
| Observe | [streams.py](../streams.py), [shadow.py](../shadow.py) | Public feeds only, no order messages or exchange credentials |

Prices enter the matcher as integer micro-USDT, quantities as hundred-millionths of BTC and timestamps as UTC microseconds. Positive trade quantity denotes a buy aggressor. The four outputs per side represent 100 ms, 25 ms, 250 ms and the queue variant. A positive output is the exchange fill timestamp. Zero denotes unfilled, −1 post-only rejection and −2 a missing or stale quote.

The binary model stores a numeric baseline and the fitted nodes of each tree. The Python exporter depends on the pinned scikit-learn tree layout. The Rust reader checks dimensions, child offsets and finite values. It consumes little-endian 32-bit feature rows and returns 64-bit probabilities. A difference above 1e−12 or any threshold disagreement stops the historical run.

## 5. Run the optional feed check

After the six historical fits, use the same cache with access to the public Binance and Bybit streams.

```bash
python shadow.py --seconds 600
```

The script allows ten seconds to connect and a full minute to populate the feature windows. It evaluates both sides on both venues at one-second UTC boundaries, using the frozen sixth-fold **1 bp** model. Three connections carry the Binance order book, Binance aggregate trades and mark updates, and Bybit book, trade and ticker updates. See the official [Binance stream reference](https://developers.binance.com/docs/derivatives/usds-margined-futures/websocket-market-streams), [Bybit connection guide](https://bybit-exchange.github.io/docs/v5/ws/connect), [order book](https://bybit-exchange.github.io/docs/v5/websocket/public/orderbook) and [ticker definitions](https://bybit-exchange.github.io/docs/v5/websocket/public/ticker).

The guard suppresses decisions on a disconnected input, during re-warmup, when quotes are over two seconds old, when the most recent trade is over 30 seconds old, when ticker updates are over ten seconds old or when the local decision exceeds 100 ms. A reconnect resets the affected buffers. Only aggregate diagnostics go to `local/shadow.json`. Scheduled-to-ready times exclude order routing, acknowledgements and settlement. This is a live feed check, so the counts will vary.

## 6. Reproduce the carry and execution studies

Use Python 3.12 with the same requirements and one OpenMP and BLAS thread. For these extensions the Python code is sufficient. The public files have separate manifests for development, evaluation and the later execution checks.

```bash
python archives.py --subset development
python carry.py design
python archives.py --subset evaluation
python carry.py evaluate
python reconcile.py
python archives.py --subset execution
python minute_stress.py
```

The default cache is `local/`. To reuse a different one, supply `--cache PATH` to **every** command. A forward run verifies the published summaries and stops on a changed file or metric. Reference snapshots use the pinned environment. Different numerical libraries may cause small rounding differences. Do not replace the original results to resolve a discrepancy.

- [Decision rule](carry-design.md) and [selection results](../evidence/carry_design.json) define the model and threshold grid.
- [Evaluation](carry.md) gives the cash reconciliation, collateral guard, time-block resampling, minute checks and limitations.
- Only prices and rates observable by the decision cutoff enter the model. Minute bars reprice a fixed order list after the study.

## 7. Reproduce quote transfer

Download each pair of venue histories from the public first-of-month archive. Run the BTC feature and trade-through replay before scoring the other symbols. One paired day is processed at a time. Reserve at least 20 GB for compressed inputs and scratch files. A full build of the original BTC study needs additional working space.

```bash
python acquire.py --jobs 3
python sweeps.py --symbol BTCUSDT
python wide.py --symbol BTCUSDT
python transfer.py --symbol ETHUSDT
python sweeps.py --symbol ETHUSDT
python wide.py --symbol ETHUSDT
python transfer.py --symbol SOLUSDT
python sweeps.py --symbol SOLUSDT
python wide.py --symbol SOLUSDT
python transfer.py --symbol XRPUSDT
python sweeps.py --symbol XRPUSDT
python wide.py --symbol XRPUSDT
python replication.py
python verify.py
```

The selection rule and follow-up differ. See [wide-quote mechanics](wide-design.md) and the [instrument transfer record](transfer.md). Each block trains only on earlier BTC observations. The scorer keeps individual candidate outcomes in the local cache and compares aggregate results with the repository. Run a fresh build after changing the code, inputs or environment. Use `--resume` on `sweeps.py` only to finish an interrupted run of the same version.

No source tapes, individual predictions, model binaries, position schedules or raw order logs are included in the repository. Only source code, methodology, file fingerprints, tests and aggregate research outputs are distributed.

## 8. Evaluate the decision to change hedges

Set `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1` and `OPENBLAS_NUM_THREADS=1` for this section. Keep the same local cache throughout. The published fingerprints are inputs to verification. An archive revision or a changed summary should stop the run. Leave the initial recording option off.

The first block adds dated contracts, the common minute tape and the extension. You can skip each completed step. Run the [original carry steps](reproduction.md#6-reproduce-the-carry-and-execution-studies) first when rebuilding from an empty cache.

```bash
python delivery_archives.py --subset development
python delivery_design.py
python delivery_archives.py --subset evaluation
python delivery_evaluate.py
python delivery_archives.py --subset execution
python delivery_minutes.py
python delivery_extension.py --fetch
python delivery_extension.py
python delivery_checks.py
```

The [funding correction](adaptive.md), [cross-venue comparison](reference.md) and [positioning study](positioning.md) use the same capital, spot path, benchmark and final exit. Each of the three stages checks the choices, calendar results and execution diagnostics against the published records.

```bash
python adaptive_study.py design
python adaptive_study.py evaluate
python adaptive_audit.py
python reference_data.py development
python reference_study.py design
python reference_data.py evaluation
python reference_study.py evaluate
python reference_audit.py
python positioning_data.py development
python positioning_study.py design
python positioning_data.py evaluation
python positioning_study.py evaluate
python positioning_study.py audit
```

The [exploratory checks](robustness.md) keep the five-input correction fixed. The selection test uses published monthly aggregates. The other checks need the local archives.

```bash
python position_only.py
python selection_check.py
python participation.py
python turnover_check.py
python positioning_extra.py --fetch
python positioning_extra.py
python switch_figure.py --check
```

For the [inverse comparison](positioning-transfer.md), start with the earlier inverse accounts to reproduce the controls. The last data step adds the eight other markets' historical positioning records.

```bash
python inverse_archives.py --subset development
python inverse.py design
python inverse_archives.py --subset evaluation
python inverse.py evaluate
python inverse_transfer.py controls
python inverse_archives.py --subset transfer
python inverse_transfer.py transfer
python positioning_transfer.py --fetch
python positioning_transfer.py
python verify.py
```

The [offline audit](../verify_positioning.py) checks record fingerprints, training dates, both calendar contributions, fees and position changes, matched fill limits, the strategy search and results by asset. Offline checks catch arithmetic or reporting errors. Reconstructing prices and orders requires the archived inputs above.

## Original BTC evidence map

- [coverage.json](../evidence/coverage.json) reports file digests, excluded records, clock reversals and simulated match counts.
- [venue_days.json](../evidence/venue_days.json) records one aggregate observation per held-out venue and date, with model diagnostics, inventory and P&L for each scenario.
- [summary.json](../evidence/summary.json) reports primary folds, comparisons, confidence intervals and execution sensitivity.
- [risk.json](../evidence/risk.json) keeps the exploratory tail models and extra date separate.
- [shadow.json](../evidence/shadow.json) records the original read-only timing check.

No source observation, account identifier, fitted model, individual forecast or order history is required for the standalone audit.
