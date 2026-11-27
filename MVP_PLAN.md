# BTC Spot and Perpetual Market Data MVP

Build a reliable local dataset for Bitcoin market research. Collect public spot and USDT-margined perpetual data continuously, calculate comparable indicators per venue, and make the results inspectable in a small dashboard. [APP_OVERVIEW.md](APP_OVERVIEW.md) describes the current implementation and its limits. [README.md](README.md) has the setup and run commands.

## Scope

| Venue | Spot | USDT-margined perpetual |
| --- | --- | --- |
| Bybit | `BTCUSDT` with category `spot` | `BTCUSDT` with category `linear` |
| OKX | `BTC-USDT` | `BTC-USDT-SWAP` |

Use Python, public REST and WebSocket feeds, compressed JSONL for raw archives, Parquet for processed data and indicators, DuckDB for queries, and Plotly for the local dashboard. Collect closed one-minute OHLC and traded volume and both order books for each venue. For perpetuals, collect last, mark and index prices, open interest, indicative and settled funding, and reported liquidation events. The OKX spot ticker also supplies a last price. Derive spread and depth from sampled order books.

Future research can ask whether sharp open-interest declines, observed liquidations, and thinning liquidity precede price continuation or reversal at four-hour and 24-hour horizons. The collection MVP ends with a usable dataset and dashboard. Additional venues or assets, a research report, standalone replay or audit workflows, a persistent SQL catalog, backtesting, predictive models, trade execution, cloud deployment, and alerts are outside this scope.

## Shared contracts

- Provider adapters own instrument IDs, feed configuration, native field mapping, unit conversion, and stream rules. Register providers under `api/`. Collection and indicators run through that package. `repo/` owns storage and queries. `ui/` presents data from the API.
- Preserve venue, market type, symbol, dataset, UTC exchange and receipt times, stable record keys, schema version, and a reference to the original payload. Normalize the symbol to `BTCUSDT` and distinguish `spot` and `linear` even when timestamps match.
- Keep raw payloads immutable. Group raw, processed, and indicator data by venue. Partition normalized Parquet within each venue by market and symbol, dataset, and UTC date. Use stable keys and atomic replacement so interrupted or repeated writes leave readable data. Preserve distinct reported events that share a timestamp.
- Keep missing, invalid, or stale inputs null. Record liquidation connection coverage separately from reported events. Log feed errors, reconnects, and detected book gaps as they occur.

## Work stages

The stages are listed in integration order. Each stage can be implemented and tested independently with fixtures that satisfy its input contract. Run the targeted tests and the offline regression suite. Record live checks separately, with the tested UTC window and any acceptance criteria still pending.

### 1. Setup and storage

Feed synthetic records and raw envelopes into the repository and exercise command-line validation in a temporary directory.

- **Acceptance.** A fresh environment can install the declared dependencies. Options resolve the transport, venue, cadence, and root or fail with a clear error. Raw and processed observations stay separate by venue and market. Repeated writes preserve stable keys and raw provenance, and an interrupted write leaves the previous Parquet file readable. Local market data and environment artifacts are ignored.
- **Validation.** Run `python -m pip check` and `python -m pytest tests/test_setup.py tests/test_storage.py tests/test_architecture.py`. Check the ignore rules with `git check-ignore`. Use fixture writes to verify exact values, raw round-trips, separation, deduplication, and atomic replacement.

### 2. REST collection

Feed mocked Bybit and OKX responses into the adapters and verify their raw archives and normalized rows.

- **Acceptance.** Poll candles and prices each minute, perpetual open interest every five minutes, and indicative and settled funding each minute. Publish closed candles with BTC volume and USDT turnover. Preserve separate indicative and realized funding fields. Backfill candles and settled funding on both venues and historical open interest on Bybit wherever the exchange makes data available.
- **Validation.** Run `python -m pytest tests/test_rest.py tests/test_okx.py`. Exercise forming candles, overlapping pages or polls, response errors, retries, instrument mismatches, and venue-specific field mappings. Verify the UTC backfill range, stable processed keys, and raw references. Run a bounded public REST check for each venue and record the covered feeds.

### 3. WebSocket collection

Feed simulated subscriptions, snapshots, deltas, and liquidation batches into the stream adapters. Stage 2 can be represented by fixture instrument metadata where needed.

- **Acceptance.** Maintain independent spot and perpetual books and sample up to 50 levels per side every 20 seconds by default, with a 10-30 second configurable cadence. Detect invalid or crossed books and protocol-defined sequence problems. Require a fresh snapshot after reconnect. For OKX perpetual quantities, use public contract metadata to convert contracts to BTC. Preserve raw messages, deduplicated reported perpetual liquidations, and acknowledged coverage intervals.
- **Validation.** Run `python -m pytest tests/test_websocket.py tests/test_okx.py`. Verify book changes and deletions, invalid books, sequence resets or gaps, fresh snapshots on reconnect, distinct liquidation events sharing a timestamp, repeated delivery, and coverage gaps. Use a bounded live run for both books and liquidation subscriptions. Where the live window yields no events, use fixtures to verify event parsing and record that distinction.

### 4. Indicator calculation

Use fixture Parquet or normalized observations for each venue. Publish one series per venue and align spot and perpetual inputs on a UTC minute-close grid.

| Indicator | Acceptance calculation |
| --- | --- |
| Perpetual premium | Perpetual last price divided by index price, minus one |
| Open-interest change | Current BTC open interest divided by the prior five-minute slot's BTC open interest, minus one |
| Funding | Separate indicative and settled decimal rates |
| Spread | Best ask minus best bid in USDT, and the same spread divided by the midpoint times 10,000 in basis points |
| Displayed depth | Sum the sampled book quantities in BTC per side, separately for spot and perpetual |
| Reported liquidation intensity | Reported USDT notional divided by perpetual USDT turnover in the same minute, with recorded coverage and positive turnover |

- **Acceptance.** Include price, mark price, one-minute returns and volume. Keep source timestamps and quality flags available. Live indicators and historical exports apply the receipt cutoff one minute after the close. A covered minute with no reports and positive turnover has zero intensity. Incomplete coverage or an invalid denominator yields null intensity. Liquidation notional uses each venue's reported price convention and measures reported activity.
- **Validation.** Run `python -m pytest tests/test_indicators.py tests/test_pipeline.py`. Compare formulas against hand-calculated fixtures, test midnight boundaries and stale/future values, confirm availability cutoffs and covered versus uncovered liquidation windows, and check that repeated writes leave stable keys. Confirm the default runner schedules indicator output for both adapters.

### 5. Dashboard

Serve the dashboard from fixture partitions. Use the indicator API for its data and keep presentation in `ui/`.

- **Acceptance.** Show one selected venue with aligned UTC charts for the six indicator groups and price, return, and volume context. Label markets and units, show gaps, and provide an empty state. Chart filters use UTC dates.
- **Validation.** Run `python -m pytest tests/test_dashboard.py tests/test_pipeline.py`. Check expected traces, gaps, UTC date filters, and an empty range. Open the fixture dashboard and verify linked chart ranges and labels.

### 6. Integrated acceptance

- **Acceptance.** The default API command starts both providers, saves queryable raw and processed data and per-venue live indicators, and recovers from routine feed interruptions. Stopping and restarting against the same isolated directory preserves existing data without duplicate normalized rows. The indicator export and dashboard read the stored data.
- **Validation.** Run `python -m pytest`, then run a bounded live check in an isolated root. Restart against that root and compare normalized keys and raw references. Inspect errors, subscriptions, book recovery evidence, and coverage gaps. Run the indicator export and dashboard against the same root. Record the tested UTC window and separate fixture evidence, live evidence, and any unverified behavior.

## Exchange references

Verify endpoint availability, limits, pagination, units, and protocol semantics against exchange documentation when changing a feed. [Bybit V5 API](https://bybit-exchange.github.io/docs/v5/intro) and [OKX V5 API](https://www.okx.com/docs-v5/en/)
