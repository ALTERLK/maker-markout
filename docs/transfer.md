# Wider quotes beyond BTC

[First transfer rule](https://github.com/ALTERLK/maker-markout/commit/4f176a0a69008bc6c10bce213159dc5c5a5fe4c4) · [Matching assumptions and costs](wide-design.md) · [ETH results](../evidence/wide_eth.json) · [ETH fingerprints](../evidence/transfer_files.json)

## First transfer to ETH

The fixed 12 bp policy at 100 ms improved the net outcome from **−5.99 to −0.93 bp per unit of entry notional** on ETH. It did not break even. The model retained 270 simulated round trips across 20 dates against 1,303 unfiltered trades across 24 dates. The model could not use ETH labels. The replay read 246,233,154 quote, trade and derivatives updates.

| ETH rule | Round trips | Net per entry | Net USDT |
| --- | ---: | ---: | ---: |
| All eligible quotes, 12 bp | 1,303 | −5.99 bp | −100.00 |
| Predicted positive, 12 bp | 270 | −0.93 bp | −3.12 |
| All eligible quotes, 24 bp | 165 | −2.46 bp | −4.86 |
| Predicted positive, 24 bp | 80 | +4.22 bp | +3.99 |

The primary filter earned 16.77 USDT gross. Fees took 16.09 and slippage and other execution charges took 3.80. Its largest daily loss was 3.18. With higher trading frictions, the primary estimate deteriorated to −2.34 bp. Lower turnover alone can reduce total losses, so the comparison uses net value per unit of entry notional as well.

**The profitable 24 bp result on ETH is exploratory.** It came from looking at the full grid. One date contributed 2.04 USDT of its 3.99 USDT net. The same setting lost money on nine BTC design round trips.

## Follow-up rule fixed before SOL and XRP replay

A wider limit may compensate for adverse selection but miss most ordinary trading. Take that trade-off to two additional instruments together. Keep the BTC models and six rolling origin dates unchanged. The primary setting here is positive predicted net value, 24 bp from the touch and 100 ms latency. The 12 bp setting, unfiltered quotes, 250 ms latency and a common higher-cost assumption are pre-specified comparisons. Do not substitute one for the primary result.

- Use SOLUSDT and XRPUSDT on the same venues and 24 first-of-month dates. Use 1 SOL on a 0.01 USDT grid and 50 XRP on a 0.0001 USDT grid. These research sizes and rounding conventions are fixed across dates. Historical exchange filters may differ.
- Report both primary estimates separately and their equally weighted mean in bp of one-way entry notional. Require **both** estimates to be positive to call the sign replicated. Re-sample calendar dates jointly across assets for a 95% percentile interval on the mean. Drop and count zero-denominator draws. Also report the result without each instrument's best date.
- This is an instrument transfer with shared calendar shocks. It is not a new future period. The models use quantities in native units, so changes in lot conventions and depth can shift the feature distribution. An economic edge would require independent time periods and credible queue and fill records.

## Follow-up result

The [fixed rule](https://github.com/ALTERLK/maker-markout/commit/368c9e6841028d5e48ab9fabc04eba33c82c3a19) failed the sign check on both instruments. The additional entry spread and reduced trading frequency still left a loss after exits. Each number below is net bp per unit of one-way entry notional, except the count columns.

| Contract | Active dates | Round trips | All quotes | Filtered | Higher costs | 250 ms | Without best date |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SOLUSDT | 16 | 58 | −6.61 | −3.87 | −5.86 | −3.08 | −6.94 |
| XRPUSDT | 14 | 176 | −8.24 | −9.54 | −11.12 | −4.14 | −10.12 |

The equally weighted mean was **−6.71 bp**. The paired 95% date bootstrap interval ran from −11.90 to +1.80 bp across 10,000 draws, with no empty draws. The interval includes zero. The small sample and concentration matter. One XRP date lost 16.18 USDT against 17.63 USDT of losses for the entire filtered run. Removing the worst date after observing the loss would invalidate the comparison.

The initial BTC evidence, the first transfer and the two-symbol follow-up address different questions. The original 5 bp classifier ranks the risk of adverse price moves conditional on a fill. The new regression targets a realised entry and exit. A tail-risk score does not estimate the expected P&L of a quoting policy.

**Decision.** Reject a single universal distance and threshold. An execution study with actual order lifecycles would need to estimate fill probability, queue priority and the cost of rebalancing inventory under a fixed risk budget. The existing evidence is insufficient to deploy.

### Coverage and evidence

| Instrument | Paired dates | Source rows | Aggregate evidence |
| --- | ---: | ---: | --- |
| BTCUSDT | 36 | 294,368,067 | [Original coverage](../evidence/coverage.json) · [Wide development results](../evidence/wide_btc.json) |
| ETHUSDT | 24 | 246,233,154 | [Transfer](../evidence/wide_eth.json) |
| SOLUSDT | 24 | 136,662,878 | [Source fingerprints](../evidence/transfer_sol_files.json) · [Transfer](../evidence/wide_sol.json) |
| XRPUSDT | 24 | 135,678,290 | [Source fingerprints](../evidence/transfer_xrp_files.json) · [Transfer](../evidence/wide_xrp.json) |
| **Total** | **108 instrument-days** | **812,942,389** | [Paired bootstrap](../evidence/replication.json) |

Rows count quotes, trades and derivative updates on Binance Futures and Bybit before cleaning. The BTC history is counted once even though the models reuse it. The extra December BTC check and all separate carry candles are excluded. BTC uses 12 warm-up dates, so the wide BTC result file counts evaluation rows only. All six fits use earlier BTC dates. [Reproduction steps](reproduction.md).
