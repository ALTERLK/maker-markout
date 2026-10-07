# What would change the trading decision?

The first study found that a short-horizon classifier could rank adverse fills. Executing at the touch still lost money. There are two different hypotheses worth testing.

1. **Rest further back.** Does requiring a much larger move before taking inventory pay for toxic fills and an explicit exit? Use BTC on Binance Futures and Bybit for design. Apply the resulting rule to ETH without training on ETH. Keep the original BTC results in the record.
2. **Trade less often.** Does a model of funding and basis make it worthwhile to hold matched spot and perpetual positions? Compare against keeping the same hedge open, following recent funding and sitting in cash. A positive cash return and a positive contribution from the model are different findings.

## Data boundaries

| Study | Development | Evaluation |
| --- | --- | --- |
| Wider quotes | BTCUSDT, first day of each month from Dec 2023 through Nov 2026 | ETHUSDT, first day of each month from Dec 2024 through Nov 2026. Use only BTC dates strictly earlier than each scoring block. |
| Matched carry | Jan 2021 through Dec 2024, with Jan 2023 through Dec 2024 for model comparison | Jan 2025 through Nov 2026, continuously, both BTCUSDT and ETHUSDT |

These are retrospective tests. The earlier BTC research already covered selected days within the later calendar period. The carry panel, target and trading rule are new. Neither experiment is a forward trading record.

## Building the carry panel

[Binance public archives](https://github.com/binance/binance-public-data) supply hourly spot, USD-M perpetual and mark-price bars, plus historical funding settlements. The two archive manifests have disjoint monthly keys. Each file is checked against its recorded size and SHA-256 digest. The January 2025 change in spot timestamp units is handled before alignment.

- Use the last complete hour before 00:00 UTC and funding strictly before that boundary. A signal cannot trade until 01:00 UTC. Reject incomplete, missing and zero-volume execution bars. Carry forward a price only for accounting and historical features.
- A short receives signed funding on the matched quantity held across each settlement. Use the mark candle open as a price approximation, falling back to the corresponding perpetual reference price for missing marks. A missing funding interval stops the run.
- A 28-day supervised label measures the fall in the perpetual premium in quote currency plus intervening signed funding, divided by entry spot. Both legs have identical base units. An invalid entry or exit is ineligible for training. No future availability flag enters a prediction.
- Report funding, change in basis, fees and slippage separately. Include cash collateral in the return denominator and pay to close all positions. Reconcile the ledger and report stress cases even if a benchmark wins.

The design data for each asset span 35,064 hours and 4,383 settlements. Each has 19 unavailable spot bars and one unavailable perpetual bar. Missing marks affect 24 BTC and six ETH settlement references. See the [input fingerprints](../evidence/carry_development_files.json).
