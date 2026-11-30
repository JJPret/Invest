# Application overview

## How to use

Run these commands from the repository root in PowerShell. Install the Python environment first if needed. [Setup instructions](README.md#run-the-application)

### Collect live data

Choose a collection mode. Each command runs for Bybit and OKX until you press Ctrl+C.

| Mode | Command | What it collects |
| --- | --- | --- |
| REST only | `.venv/Scripts/python -m api rest` | Polls candles, volume, prices, open interest, and funding. |
| WebSocket only | `.venv/Scripts/python -m api websocket` | Streams spot and perpetual order books and reported perpetual liquidations. |
| Both | `.venv/Scripts/python -m api` | Runs both collectors and publishes live minute-level indicators. |

Add `--venue bybit` or `--venue okx` to collect one exchange. Add `--once` to REST for a single poll or `--duration 180` for a three-minute check. Keep live collection running for indicative funding and reported liquidations.

### Import historical data and update weekly

Run the initial import once.

```powershell
.venv/Scripts/python -m api history run
```

Run the update once a week.

```powershell
.venv/Scripts/python -m api history update
```

Both commands cover available history from 1 January 2024 UTC through the latest closed minute. The weekly update fills missing periods and rechecks recent data. Imported observations go to the venue partitions under `data/`, and manifests and reports go to `data/_history/`. The `--data-dir` option changes both paths. If you rely on OKX five-minute open interest, use the following command every few days because its backfill window is about five days.

```powershell
.venv/Scripts/python -m api history update --exchange okx --dataset open_interest
```

The final line of each import shows the total elapsed time.

For historical spread and depth, preview the order-book catalog, then run the budgeted import. Reuse the import command for weekly book updates. The 50 GB example caps downloads per run. [Historical backfill guide](api/HISTORY.md)

```powershell
.venv/Scripts/python -m api history plan --dataset orderbook --dry-run
.venv/Scripts/python -m api history update --dataset orderbook --l2-mode features --budget-gb 50
```

### Open the dashboard

Start the dashboard in a separate terminal and open `http://127.0.0.1:8050` in your browser.

```powershell
.venv/Scripts/python -m ui.dashboard
```

The dashboard opens Bybit by default. Add `--venue okx` to view OKX. Use the dashboard's UTC date controls to view historical data. The default storage folder is `data/`. If you use a custom folder, pass the same `--data-dir` path to collection, backfill, and the dashboard.

## Overview

Invest collects public Bitcoin spot and USDT-margined perpetual market data from Bybit and OKX. One process collects and validates the feeds, stores the raw and normalized data, and publishes minute-level indicators for each venue. An optional local dashboard displays one venue at a time. The independent batch command discovers and imports available history from 1 January 2024 UTC into the same venue partitions. [MVP_PLAN.md](MVP_PLAN.md) defines the scope and acceptance criteria.

## Code map

| Location | Responsibility |
| --- | --- |
| `api/__main__.py` | Routes `python -m api` to live collection, batch backfill, or indicator export. |
| `api/client.py` and `api/order_book.py` | Share transport retries, WebSocket reconnects, and normalized price-level mechanics across providers. |
| `api/live/collection.py` | Runs a REST worker and separate spot and perpetual WebSocket workers per venue. Archives payloads, validates records, and schedules indicator output. |
| `api/live/sources/` | Live REST feeds, provider schemas, and WebSocket subscription and recovery rules for Bybit and OKX. |
| `api/venues/` | Shared instrument IDs, quote mappings, and exchange-specific REST request handling. |
| `api/schema.py` | Defines shared Pydantic output models and their Parquet columns. |
| `api/history/` | Runs historical backfill, archive processing, and coverage audits. The historical Bybit and OKX adapters live under `sources/`. |
| `api/indicators/` | Aligns processed observations, calculates indicators, and serves output to the dashboard and export command. |
| `repo/market_data.py`, `repo/storage.py`, and `repo/database.py` | Manage market-data paths and reads, provide atomic file writes, and query Parquet through DuckDB. |
| `repo/trades.py` | Stage, merge, and query trade partitions in bounded batches. |
| `ui/` | Serve the local dashboard and render Plotly charts from the indicator API. |
| `tests/` | Check adapters, storage, calculation, dashboard, and end-to-end paths with offline fixtures. |
| `investigate/` and `trade/` | Document the boundaries for future investigation and trading work. |

To add a live provider, declare its instrument and quote mappings under `api/venues/` and register its feeds, schemas, and stream adapter in `api/live/sources/`. Add historical routes under `api/history/sources/` when available. Both workflows use the same storage layout. The `python -m api` command runs collection and accepts the `indicators` subcommand for exports.

## Feeds and cadence

The [dashboard data and backfill table](README.md#dashboard-data-and-backfill) lists historical availability by venue. See the [API data contracts](api/README.md) for each venue's feed inventory, request parameters, raw response fields, normalized Parquet schemas, and file locations.

Bybit uses `BTCUSDT` in the `spot` and `linear` categories. OKX uses `BTC-USDT` for spot and `BTC-USDT-SWAP` for its perpetual. Both adapters normalize to `BTCUSDT` and retain venue and market type.

| Feed | Current behavior |
| --- | --- |
| OHLC and volume | Both venues and markets. Poll closed one-minute REST candles with BTC volume and USDT turnover. |
| Last, mark, and index prices | Poll perpetual prices each minute. Bybit bundles them in the ticker, and OKX uses separate endpoints. OKX also supplies a spot last-price ticker. |
| Open interest | Poll perpetual open interest in BTC every five minutes. Bybit returns a recent series. OKX returns a current instrument snapshot. |
| Funding | Poll indicative and settled perpetual funding each minute. OKX uses the realized rate for settled records. |
| Order books | Reconstruct both markets from WebSocket messages and sample up to 50 levels per side every 20 seconds by default. OKX perpetual quantities are converted from contracts using archived public instrument metadata. |
| Reported liquidations | Persist perpetual events and track connection coverage from the subscription acknowledgment. OKX exposes a limited swap liquidation stream. The adapter keeps BTC-USDT-SWAP reports in the normalized dataset. Notional is estimated from the venue's reported liquidation price and BTC quantity. [OKX API documentation](https://www.okx.com/docs-v5/en/) |

The adapters skip unfinished candles and validate incoming records. Each provider declares its output models in `schema.py`. The collector validates normalized observations with those Pydantic models before writing Parquet and derives the stored columns from the same models. Bybit checks update regressions and snapshot resets. OKX checks the sequence link between updates. Both reject invalid or crossed books and start with fresh book state on reconnect. Collection errors and subscription messages appear in the terminal.

## Historical coverage

`python -m api history run` backfills closed trade, mark and index candles, open interest and settled funding. `update` scans existing partitions, extends the range, and rechecks recent REST overlap. The optional archive modes replay spot and perpetual books to top-50 samples or import tick trades. Missing source history and delayed publications appear in the [coverage report](api/HISTORY.md#coverage-and-storage). The live collector remains the source for indicative funding and reported liquidation observations.

Queries use exchange time to align retrospective closed candles and historical book samples. Historical mark and index candles retain their own datasets. The retrospective premium may use the two same-minute closes. Live indicators and point-in-time exports still use the original receipt cutoffs.

## Storage and timing

| Path under the data root | Contents |
| --- | --- |
| `<venue>/raw/<market>-<symbol>/<dataset>/<UTC-receipt-date>/` | Timestamped native payloads in compressed JSONL. A WebSocket batch can contain books, liquidation events, and acknowledgments. |
| `<venue>/processed/<market>-<symbol>/<dataset>/<UTC-exchange-date>/records.parquet` | Normalized records with UTC exchange and receipt times, stable keys, schema metadata, and a raw reference. Idempotent upserts retain the recorded receipt for unchanged observations. |
| `<venue>/indicators/live/<UTC-minute-close-date>/records.parquet` | Automatically published indicator rows keyed by UTC minute close and separated by venue. |
| `_history/` | Source probes, manifests and CSV/Markdown coverage reports. |
| `<venue>/indicators/backfilled/<UTC-date>/records.parquet` | Retrospective indicators for changed days. |
| `<venue>/indicators/historical.parquet` | On-demand historical indicator export for the selected venue. |

Each venue's raw data, normalized observations, and indicators share its folder. Raw references are relative to the data root. For analysis, `repo.market_data.load_feed()` reads one venue at a time and `api/schema.py` defines the common schemas for comparing or combining the results.

Live indicators and historical exports use a decision cutoff one minute after the candle close. The live worker calculates at 35 seconds past the decision minute to let stream workers flush. Spread uses the best bid and ask, and depth sums the sampled levels for each side. Liquidation intensity uses reported notional, same-minute perpetual turnover, and recorded coverage. Missing inputs remain null. The dashboard recalculates from normalized observations when it requests charts. It is retrospective and can show later-backfilled candles, open interest, and settled funding by exchange time. The export command reads the same stored inputs and writes a separate receipt-aware Parquet file.

Use `.venv/Scripts/python -m api indicators --venue okx` to export receipt-aware OKX indicators. Select the same data root as the collector when using `--data-dir`.

## Test runs and older outputs

- `data/_runs/smoke/` groups short live verification runs. The acceptance run under `data/_runs/` holds broader release checks. Older runs retain their original layouts.
- `data/_runs/logs/` holds saved diagnostics. The normal interactive collector writes to the terminal. Files are useful when running a collector in the background.
- `data/_archive/` holds outputs from retired replay and research commands and the original files from the storage migration. The current collector and dashboard read the venue folders.
- Backfill is an optional way to retrieve available historical REST observations. It writes to the same layout as live collection. Use a separate data root if you are already collecting for that venue.

## Operational limits and validation evidence

The collector is a local process and uses one writer per venue and data root. Historical indicator files are calculated from the normalized versions currently stored. When a source corrects a row after its receipt cutoff, earlier payloads are retained in the raw archive and historical exports can omit the corrected value. The project scope leaves automated research reports and trading outside the current application.

Offline tests cover the provider adapters, data path, dashboard, and indicator timing. A bounded live run collected both venues and wrote indicator rows for each. A separate OKX backfill retrieved spot and perpetual candles and settled funding. Liquidation subscriptions were checked live and event parsing was checked with fixtures. These checks establish tested paths for a short collection window. Refer to the MVP plan for the extended restart and coverage checks.

## Historical validation

Offline fixtures exercise UTC boundaries, gaps, repeat imports, archive parsing and integrity, order-book sequence handling, and retrospective dashboard reads. Live isolated imports verified 1?3 January 2024 on both venues for trade, mark and index candles and for Bybit five-minute open interest. Both venues returned 3,188 settled funding rows from 1 January 2024 through 28 November 2026 08:00 UTC. The five-minute OKX source returned roughly five days of observations. See the [live history report](api/HISTORY.md#live-validation) for the coverage and archive pilots.
