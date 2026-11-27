# Application overview

Invest collects public Bitcoin spot and USDT-margined perpetual market data from Bybit and OKX. One process collects and validates the feeds, stores the raw and normalized data, and publishes minute-level indicators for each venue. An optional local dashboard displays one venue at a time. [MVP_PLAN.md](MVP_PLAN.md) defines the scope and acceptance criteria.

## Code map

| Location | Responsibility |
| --- | --- |
| `api/__main__.py` and `api/__init__.py` | Provide the `python -m api` entry point and register Bybit and OKX. |
| `api/client.py` and `api/order_book.py` | Share transport retries, WebSocket reconnects, and normalized price-level mechanics across providers. |
| `api/collection.py` | Runs a REST worker and separate spot and perpetual WebSocket workers per venue. Archives payloads, validates records, and schedules indicator output. |
| `api/bybit/` and `api/okx/` | Define endpoint parameters, native instrument IDs, field mappings, unit conversions, subscription and recovery rules, and the feeds that supply reference prices and indicative funding. |
| `api/schema.py` | Defines shared Pydantic output models and their Parquet columns. |
| `api/indicators.py` | Aligns processed observations, calculates indicators, and serves output to the dashboard and export command. |
| `repo/market_data.py`, `repo/storage.py`, and `repo/database.py` | Manage market-data paths and reads, provide atomic compressed JSON and Parquet writes, and query Parquet through DuckDB. |
| `ui/` | Serve the local dashboard and render Plotly charts from the indicator API. |
| `tests/` | Check adapters, storage, calculation, dashboard, and end-to-end paths with offline fixtures. |
| `investigate/` and `trade/` | Document the boundaries for future investigation and trading work. |

To add a provider, define its feeds and normalizers, implement its stream protocol, declare its quote-feed mapping, and register it in `api/__init__.py`. The collector uses the same runner and storage layout for both existing adapters. The `python -m api` command runs collection and accepts the `indicators` subcommand for exports.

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

## Storage and timing

| Path under the data root | Contents |
| --- | --- |
| `<venue>/raw/<market>-<symbol>/<dataset>/<UTC-receipt-date>/` | Timestamped native payloads in compressed JSONL. A WebSocket batch can contain books, liquidation events, and acknowledgments. |
| `<venue>/processed/<market>-<symbol>/<dataset>/<UTC-exchange-date>/records.parquet` | Normalized records with UTC exchange and receipt times, stable keys, schema metadata, and a raw reference. Idempotent upserts retain the recorded receipt for unchanged observations. |
| `<venue>/indicators/live/<UTC-minute-close-date>/records.parquet` | Automatically published indicator rows keyed by UTC minute close and separated by venue. |
| `<venue>/indicators/historical.parquet` | On-demand historical indicator export for the selected venue. |

Each venue's raw data, normalized observations, and indicators share its folder. Raw references are relative to the data root. For analysis, `repo.market_data.load_feed()` reads one venue at a time and `api/schema.py` defines the common schemas for comparing or combining the results.

Live indicators and historical exports use a decision cutoff one minute after the candle close. The live worker calculates at 35 seconds past the decision minute to let stream workers flush. Spread uses the best bid and ask, and depth sums the sampled levels for each side. Liquidation intensity uses reported notional, same-minute perpetual turnover, and recorded coverage. Missing inputs remain null. The dashboard recalculates from normalized observations when it requests charts. It is retrospective and can show later-backfilled candles, open interest, and settled funding by exchange time. The export command reads the same stored inputs and writes a separate receipt-aware Parquet file.

## Run the app

| Task | Command from the repository root |
| --- | --- |
| Collect both venues and publish live indicators | `.venv/Scripts/python -m api` |
| Collect only OKX | `.venv/Scripts/python -m api --venue okx` |
| Poll public REST feeds once | `.venv/Scripts/python -m api rest --once` |
| Export historical OKX indicators | `.venv/Scripts/python -m api indicators --venue okx` |
| Open the OKX dashboard at `http://127.0.0.1:8050` | `.venv/Scripts/python -m ui.dashboard --venue okx` |

Collection uses local files, public feeds, and terminal logs. DuckDB reads Parquet directly. Run one writer per venue and data root. Add `--data-dir` to isolate a run and point the dashboard or export at it. Add `--duration` for a bounded check. The dashboard is a separate process and defaults to Bybit.

Keep the collector running to capture order books, reported liquidations, and OKX open interest. After a reboot, restart it manually. Use past UTC timestamps with `--backfill-start` and `--backfill-end` for historical candles and settled funding on both venues, plus historical open interest on Bybit, within available exchange history.

## Test runs and older outputs

- `data/_runs/smoke/` groups short live verification runs. The acceptance run under `data/_runs/` holds broader release checks. Older runs retain their original layouts.
- `data/_runs/logs/` holds saved diagnostics. The normal interactive collector writes to the terminal. Files are useful when running a collector in the background.
- `data/_archive/` holds outputs from retired replay and research commands and the original files from the storage migration. The current collector and dashboard read the venue folders.
- Backfill is an optional way to retrieve available historical REST observations. It writes to the same layout as live collection. Use a separate data root if you are already collecting for that venue.

## Operational limits and validation evidence

The collector is a local process and uses one writer per venue and data root. Historical indicator files are calculated from the normalized versions currently stored. When a source corrects a row after its receipt cutoff, earlier payloads are retained in the raw archive and historical exports can omit the corrected value. The project scope leaves automated research reports and trading outside the current application.

Offline tests cover the provider adapters, data path, dashboard, and indicator timing. A bounded live run collected both venues and wrote indicator rows for each. A separate OKX backfill retrieved spot and perpetual candles and settled funding. Liquidation subscriptions were checked live and event parsing was checked with fixtures. These checks establish tested paths for a short collection window. Refer to the MVP plan for the extended restart and coverage checks.
