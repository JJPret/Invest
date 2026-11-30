# Codex implementation goal: BTC historical market-data backfill (Bybit + OKX)

**Specification prepared:** 28 November 2026  
**Required historical start:** `2024-01-01T00:00:00Z`, inclusive  
**End:** dynamically determined by source availability; initially through the most recent fully published, complete data, then incremental updates indefinitely  
**Scope:** BTC/USDT spot and **USDT-margined linear BTC perpetual** on **Bybit** and **OKX**. No other instruments or exchanges are in scope.

## 0. Assignment and non-negotiable principles

Extend the **existing, working** Python Bitcoin market-research application. Do **not** rebuild it, replace its architecture, overwrite its historical observations, or rewrite its existing collectors. Implement a **historical discovery, download, import, gap-detection, quality-audit and update workflow** using the existing `api/`, `services/`, `repo/`, `data/`, `tests/`, `ui/` and other relevant project layers.

**Before coding:** Read `AGENTS.md`, the root `README.md`, relevant directory READMEs, `APP_OVERVIEW.md`, `MVP_PLAN.md` and `MVP_PLAN_CODEX.md` where present. Inspect the actual code, schemas, naming, already-collected datasets and tests. Repository code is authoritative for current implementation; planning docs are not. Record baseline tests and create a concise current-to-target integration plan. If repository naming differs from this specification, **adapt this design to the real structure** rather than creating duplicate modules.

**Success:** The user can run one command to discover, download and import **all verifiably available requested historical data since 2024-01-01** from Bybit and OKX into the existing local dataset; run that command again to fill gaps and get new published history without duplicating rows; and see an explicit report of what is complete, partial, impossible to backfill, or still unverified.

- Default to **free / public / read-only sources**. Do not buy data, subscribe to paid services, enter trading credentials, place orders, or spin up cloud infrastructure.
- Do not infer that a historical series exists merely because a live REST or WebSocket endpoint exists. **Probe the earliest returned timestamp** and verify actual completeness.
- Do not claim historical data are complete if there are missing records, endpoint lookback limits, sampled feeds, unknown semantics, archived-data gaps, or unprocessed partitions.
- **Never fabricate data.** Missing liquidation records are not zero liquidation. Never backfill historical order books using present-day snapshots. Never recreate historical indicative funding from final settlement rates or a premium proxy and label it as actual indicative funding.
- Preserve exchange-specific data and provenance; never substitute another exchange's values for the missing exchange's values.
- Avoid downloading terabytes inadvertently. Implement preview/dry-run, archive-size estimates, budget caps and staged streaming imports before an optional full L2 archive import.
- Do not change the calculations or dashboard semantics unless required to incorporate the new historical data; all existing tests that passed must continue to pass.

## 1. Canonical markets and time conventions

| Logical market | Bybit API symbol + category | OKX API instrument + type |
|---|---|---|
| BTC/USDT spot | `BTCUSDT`, `spot` | `BTC-USDT`, `SPOT` |
| BTC/USDT USDT-margined linear perpetual | `BTCUSDT`, `linear` | `BTC-USDT-SWAP`, `SWAP` |

Keep distinct keys for `(exchange, market_type, instrument, dataset, frequency, timestamp, source/version)`. The shared symbol `BTCUSDT` on Bybit must **never** cause spot and perpetual data to be merged. OKX BTC-USDT perpetual is not the inverse/coin-margined `BTC-USD-SWAP`. Detect instrument-spec changes and use historical metadata where relevant.

Use UTC timestamps (prefer integer epoch milliseconds or timezone-aware `datetime`), half-open data range `[2024-01-01T00:00Z, requested_end_exclusive)`, and **closed candles only**. For archives grouped into **UTC+8 days**, fetch the necessary extra boundary files and filter individual rows by exact UTC timestamp. Store source-specific trading-time and receive-time timestamps separately. Timestamp *semantics* (event time vs bar start vs close vs publication/ingestion) must be explicit.

**End-date logic:** For ordinary closed historical REST data, collect all available fully closed periods through the latest safe point. Historical archive files can be delayed (OKX has indicated approximately T+2 for trades/candles/funding and T+3 for order books); do not label publication lag as permanent missing coverage. Weekly updates must retry these trailing days and revalidate the overlap.

## 2. Exact dataset inventory and priorities

**Every market and exchange unless marked perpetual-only.** Preserve any existing ticker/quote series, noting that the existing app has OKX spot quotes but may not collect Bybit spot ticker snapshots.

| Dataset / field | Frequency or form | Historical import target | Expected route / caveat |
|---|---|---|---|
| Spot and perpetual OHLC | 1-minute closed candles | Full available coverage from 2024-01-01 | Bybit V5 kline REST; OKX historical candles REST or bulk candlestick files |
| Spot and perpetual volume (BTC) and turnover (USDT) | 1-minute | Full available coverage | Candle fields with market-specific unit handling, else aggregate historical trades |
| Spot and perpetual last-price quotes | timestamped tick/quote as actually archived | Historical only if truly available | Trade prints != exchange ticker snapshots; distinguish imported trades, reconstructed close, and genuine quotes |
| Spot and perpetual L2 bid/ask prices and sizes | up to 50 price levels **per side** | Import available archived L2 history; derive 50-level state | OKX historical order-book files; investigate Bybit public order-book archive; no historic REST snapshot backfill |
| Perpetual mark price | 1-minute where supported | Full available coverage | Bybit `/v5/market/mark-price-kline`; OKX historical mark-price candles |
| BTC index price associated with the perpetual | 1-minute where supported | Full available coverage | Bybit `/v5/market/index-price-kline`; OKX historical index candles, correct index identifier |
| Perpetual open interest | 5-minute | Full **actually available** coverage | Bybit historical OI REST; OKX contract OI history with rolling limit (do not assume 2024 5-min available) |
| Perpetual funding rate **settled/realized** | Each funding settlement | Full available coverage | Bybit history REST; OKX historical files, REST as supplement |
| Perpetual funding rate **indicative/predicted at observation time** | 1-minute snapshots if actually archived | Import available genuine historical snapshots only | Spot ticker/mark/premium not a substitute; historical indicative snapshots may be unavailable |
| Exchange-reported perpetual liquidations | timestamp, side, size, exchange reported price | Import if a verifiable *free* archive exists or local records already exist; otherwise gap | No ordinary historical public REST endpoint established; API live feeds cannot replay 2024 |

**Derived** (use existing app calculations, do not invent new definitions):
- Spot and perpetual bid-ask spread (absolute and optionally bps);
- Displayed bid/ask depth (50-level and existing levels/bands), respecting market units and book state;
- 1-minute returns (specify arithmetic/log and exact price convention already used);
- Perpetual premium, preferably `(perp_trade_price - same_venue_index_price)/index_price`, with its timestamp methodology and units recorded;
- 5-minute open-interest change (absolute and/or percentage, avoid forward-filling through unknown data gaps);
- Reported liquidation count, notional, side and intensity relative to a documented same-market traded-volume denominator.

**Do not confuse:** exchange-reported bankruptcy/liquidation prices with actual execution prices; open interest `contracts` vs `BTC` vs `USDT`; premium index vs indicative funding; spot turnover with derivatives contract volume; absence of trades with missing trade data.

## 3. Source adapters: Bybit

**REST base documentation:** https://bybit-exchange.github.io/docs/v5/intro

### 3.1 Bybit historical REST sources (preferred for smaller fixed-interval data)

Implement an API adapter that reuses existing Bybit client and request/retry logic. Probe and page each of:

1. **Spot 1m OHLCV** — `GET /v5/market/kline?category=spot&symbol=BTCUSDT&interval=1&start=...&end=...&limit=1000`.
2. **Linear perpetual 1m OHLCV** — same endpoint with `category=linear`. Maximum 1,000 per page; reverse chronological rows require correct reordering and boundary deduplication. Spot/linear candle volume/turnover units differ from inverse contracts, which are out of scope.
3. **Perpetual mark-price candles** — `GET /v5/market/mark-price-kline?category=linear&symbol=BTCUSDT&interval=1&...`.
4. **Perpetual index-price candles** — `GET /v5/market/index-price-kline?category=linear&symbol=BTCUSDT&interval=1&...`.
5. **Optional exchange premium-index candles** — `GET /v5/market/premium-index-price-kline` if the project uses the provider-calculated premium. **Keep separate** from the custom perp premium and from indicative funding.
6. **Perpetual open interest** — `GET /v5/market/open-interest?category=linear&symbol=BTCUSDT&intervalTime=5min&startTime=...&endTime=...&limit=200&cursor=...` (cursor when returned; parse correct unit, BTC for linear BTCUSDT). Bybit's documentation indicates access toward symbol launch, but verify 2024 completeness via real responses.
7. **Settled perpetual funding** — `GET /v5/market/funding/history?category=linear&symbol=BTCUSDT&startTime=...&endTime=...&limit=200`. Be aware the endpoint rejects supplying **only** `startTime` (use both or a valid `endTime` query); funding interval varies and should be read from instrument info or record timestamps.

Use windowed pagination with correct inclusive/exclusive boundaries, retries for 429/transient failures and per-endpoint rate limits. Detect empty/short responses with no progress rather than looping forever. Do not use a live ticker endpoint to fabricate past one-minute snapshots.

Docs:
- https://bybit-exchange.github.io/docs/v5/market/kline
- https://bybit-exchange.github.io/docs/v5/market/mark-kline
- https://bybit-exchange.github.io/docs/v5/market/index-kline
- https://bybit-exchange.github.io/docs/v5/market/premium-index-kline
- https://bybit-exchange.github.io/docs/v5/market/open-interest
- https://bybit-exchange.github.io/docs/v5/market/history-fund-rate

### 3.2 Bybit historical compressed trades

Discover and import free public archives (if needed as a superior bulk source or as a way to verify/derive candles):
- Perpetual historical trades: https://public.bybit.com/trading/BTCUSDT/ ; directory listing contains daily files such as `BTCUSDT2024-01-01.csv.gz`.
- Spot historical trades: https://public.bybit.com/spot/BTCUSDT/ ; inspect actual file naming/granularity instead of assuming daily vs monthly or fixed schema.

Historical trade data is optional for **full raw-tick retention** unless selected by the user; prioritise candles and required indicators first. If trades are imported, normalise aggressor side only if the source provides it and identify resulting 1-minute OHLCV as *derived from trades* when applicable. Never double count trade and candle volume in analytics.

### 3.3 Bybit historical order books — newly discovered source

**Investigate and pilot** the publicly visible historical files at:
- https://quote-saver.bycsi.com/orderbook/linear/BTCUSDT/ — a directory listing shows daily BTCUSDT 500-level ZIP archives starting before and including **2024-01-01** (`2024-01-01_BTCUSDT_ob500.data.zip`). File naming/depth changes over time (third-party descriptions mention later `ob200`), so discover the **actual listing**, do not guess URLs.
- Investigate `https://quote-saver.bycsi.com/orderbook/spot/BTCUSDT/` separately, without assuming spot files exist or that access works.

The archive is **not** the ordinary Bybit V5 historical REST endpoint. Verify provenance, access conditions, supported schema, chronology, snapshots vs deltas, completeness, file sizes and download permission before committing to the importer. If its ownership/terms or availability cannot be verified, mark `unverified/blocked` and do not depend on it for full historical coverage.

Probe **one 2024 file, one 2025 file and one recent file** before building the generic parser. Preserve a mapping between archive schema versions. Validate order-book reconstruction (initial snapshot, event sequence and any resets), then retain **top 50 levels per side** and calculate the required 1-minute or configurable 10–30-second snapshots. Do not turn a missing book interval into a valid book by carrying state through a broken sequence.

### 3.4 Bybit historical liquidations and indicative funding

- Continue preserving *existing* locally collected `allLiquidation` WebSocket events, but do **not** treat the WebSocket endpoint as historical backfill. Investigate only genuinely existing free/public history, with evidence and coverage dates. If not available for 2024–present, leave those rows missing and report them.
- Bybit reported liquidation price may represent **bankruptcy price**, not execution price. Preserve field label and source semantics.
- Funding settlements and premium-index history do not reproduce the indicative funding-rate estimate at every historical minute; the latter is unbackfillable unless a time-stamped archive is found.

## 4. Source adapters: OKX

**Official historical download portal:** https://www.okx.com/historical-data  
**Official API guide:** https://www.okx.com/docs-v5/en/

### 4.1 OKX archive discovery API — important

Use `GET /api/v5/public/market-data-history` where accessible to **discover downloadable historical files and links**; then retrieve archives over HTTP and parse them. This is separate from the ordinary candle JSON endpoint. An SDK reference exposes required query parameter names:

- `module`
- `instType`
- `dateAggrType`
- `begin`
- `end`
- `instIdList` (for SPOT; e.g. `BTC-USDT`)
- `instFamilyList` (for SWAP; e.g. `BTC-USDT`, not `BTC-USDT-SWAP` unless the current API explicitly requires otherwise).

Modules documented by OKX/client references around November 2026:

| `module` | Archive content | Note |
|---|---|---|
| `1` | Tick trades | Published in UTC+8 archive calendar days |
| `2` | 1-minute candlesticks | Published in UTC+8 archive calendar days |
| `3` | Historical funding | Perpetual-only; UTC+8 file calendar |
| `4` | 400-level order books | UTC calendar dates; select top 50 after reconstruction |
| `5` | 5,000-level order books | Newer history, reported since Nov 2025; expensive, optional |
| `6` | 50-level order books | **Deprecation noted**, do not rely on all periods or long-term availability |

Check **current provider docs and actual response format before coding**. Only request modules supported for a given market/date. For a 50-level target, prefer a proven module 6 file where available, otherwise reconstruct and truncate 400 levels; do not download 5000 levels unnecessarily. The documented archive portal advertises L2 history since March 2023, candlesticks since July 2023, funding since March 2022 and trades since September 2021, **but exact instrument coverage and file continuity must be probed**.

Important API caveats to verify and implement: date ranges have a maximum number of inclusive calendar periods (an independently documented client describes **10**); result order may be newest-first; archive records can be truncated; URL links may expire; some modules use UTC+8 calendar dates, others UTC; roughly T+2/T+3 publication lag; endpoint rate limit around **5 requests per 2 seconds per IP**. Implement request windows conservatively with dynamic retry/rate-limit handling, and verify these against actual OKX responses. **Never hard-code third-party assumptions as immutable provider guarantees.**

Source for exact wrapper signature: https://github.com/okxapi/python-okx/blob/master/okx/PublicData.py

### 4.2 OKX historical REST sources

Use current documented public REST endpoints, existing client implementations and actual probes:

- Spot 1-minute candles: `GET /api/v5/market/history-candles?instId=BTC-USDT&bar=1m&...`; perpetual candles: `instId=BTC-USDT-SWAP`.
- Historical mark price: `GET /api/v5/market/history-mark-price-candles` for `BTC-USDT-SWAP` where supported.
- Historical BTC index: `GET /api/v5/market/history-index-candles` using the **index identifier** specified by OKX (verify e.g. `BTC-USDT` and use historical semantics).
- Historical settled funding: `GET /api/v5/public/funding-rate-history` where lookback permits; prefer archival module 3 for older data. Where a response includes both predicted `fundingRate` and realized `realizedRate`, keep **distinct** fields and verify whether the predicted value is a past pre-settlement snapshot, a final pre-settlement estimate, or another convention. It is **not** automatically a 1-minute indicative time series.
- Historical per-instrument open interest: `GET /api/v5/rubik/stat/contracts/open-interest-history?instId=BTC-USDT-SWAP&period=5m&...`, subject to actual retention. **Important:** third-party live tests in November 2026 indicate a rolling limit of around **1,440 observations** (roughly five days of 5-minute data), so **do not promise 2024–2026 5-minute OI can be retrieved**. Probe earliest accessible 5m record; shorter-window response may be *complete within retained horizon* but **not** from 2024. Also test coarser historical frequency separately without substituting daily OI for missing 5-minute OI.

OKX candle semantics: `vol` may be **contracts** for swaps; `volCcy` may be **base asset**, `volCcyQuote` quote turnover. Verify and normalise using instrument `ctVal`, `ctValCcy` and available fields, preserving original values and units. Convert swap size/volume and L2 quantities to BTC/USDT only according to instrument specification (do not presume one contract = one BTC).

### 4.3 OKX order-book and liquidation caveats

- Prefer official 2024+ downloadable L2 archive; reconstruct a valid 50-level book state for spot and SWAP separately. Work with exchange-specific sequence/prev sequence, snapshot/delta and resync conventions, not a generic parser assuming both venues behave identically.
- Historical order-book files **must not** be replaced with current REST `market/books` snapshots. They are current-state only.
- Existing OKX live liquidation messages can be retained but an exchange-published full historic liquidation archive from 2024 has **not** been established. OKX liquidation feeds may be sampled/incomplete and must never be described as *all* liquidations.

## 5. Historical source selection and fallback rules

The importer must have a **dataset/source registry** with priority ordering, support status, actual probed earliest/latest timestamps and transformation version. Different source formats may cover different dates. Suggested default:

| Data | Bybit primary | OKX primary | Fallback / warning |
|---|---|---|---|
| 1m OHLCV/turnover | REST klines | Archive module 2 or historical REST | Bulk trades aggregated if necessary; label derived |
| Tick trades / last trade | Bybit trade archives | OKX module 1 | Do not mislabel as quote snapshot |
| Perp mark/index 1m | REST historical candles | Historical mark/index REST | Availability verification required |
| 5m OI | Bybit historical OI REST | OKX historical contract OI REST | OKX retention may prevent 2024; record gap |
| Settled funding | Bybit REST funding history | OKX module 3 / REST | Account for actual funding schedule |
| Indicative funding snapshots | Existing locally archived only | Existing locally archived only | Seek verifiable archive; otherwise missing |
| Spot L2 top 50 | Investigate Bybit archive; existing local data | OKX module 6/4 | 2024 completeness to be verified |
| Perp L2 top 50 | Bybit public daily archive if validated | OKX module 6/4 | High storage/processing cost |
| Reported liquidations | Existing WS observations; verified free archive only | Existing WS observations; verified free archive only | Historical 2024 likely incomplete; explicitly missing |

If primary fails or is missing a date, try **another genuine historical source for the same exchange + market + field**. Do not silently switch to different venue, a different measurement definition, lower resolution or synthetic interpolations.

## 6. Architecture and implementation requirements

Use established application layers. Conceptual responsibilities (adapt filenames to real repository):

- `api/`: Bybit/OKX REST adapters and public archive discovery/file-download clients; no domain indicator computation, no direct application-specific persistence.
- `repo/`: reusable streaming downloads, checksum/manifest storage, compressed-file IO, atomic write, Parquet partition read/write, DuckDB views, deduplication, and date-range queries; generic across exchange/dataset. Avoid making HTTP downloads `repo/` business logic — have generic download transport in `api/` or an appropriate infrastructure module, while `repo/` handles file persistence.
- `services/`: `historical_backfill` orchestrator; source registry, missing-period planner, import/normalize/validate, resume/checkpoint, status and weekly update; reuse existing data and indicator services.
- `scripts/` or existing CLI: command-line entry points; don't build duplicate entry points if one exists.
- `tests/`: endpoint mocks, archive fixtures, data fidelity and end-to-end minimal smoke tests.
- `data/`: preserve existing `raw/`, `processed/`, `analytics/`, `research/`, and `research.duckdb` layout and schema expectations. New manifest/coverage tables may be stored alongside existing metadata or in DuckDB appropriately.
- `ui/`: no dashboard redesign required; new history must be accessible through existing services and graphs. If a monitoring/status page exists, add historical coverage indicators through services.

**Do not** implement execution, broker credentials, proprietary data purchases, cron/cloud scheduling, a new database stack or a second storage architecture.

### 6.1 Data-flow contract

`Exchange source discovery -> missing-period plan -> REST fetch or HTTP archived file download -> immutable source capture (where configured) -> format-specific parser -> canonical validated rows with provenance -> atomic append/upsert via repo -> DuckDB refresh -> existing indicator service -> dashboard/research`

Use memory-bounded streaming and columnar batches for large files. Download to `.part` temporary files; check `Content-Length` when provided, file magic type, ZIP/CSV structure and checksum (source-provided or computed SHA-256); commit atomically only after validation. Support restart at a partition boundary without losing complete work or duplicating rows. Never mark an archive complete because its HTTP status was 200 if parsing/storage failed.

### 6.2 Canonical schema and data dictionary

Use/reuse existing canonical schemas; add only needed fields. Every stored observation should retain, where applicable:

- `exchange`, `market_type`, `instrument`, `dataset`, `frequency`
- `event_ts_utc`, `bar_open_ts_utc`, `bar_end_ts_utc` as relevant; `ingested_ts_utc` **not confused with historical market timestamp**
- data values and **units**: price in USDT per BTC; BTC volume; USDT turnover; open interest raw unit plus normalised BTC/USDT as appropriate; funding decimal rate and settlement timestamp
- `source_type` (`rest_history`, `exchange_archive`, `live_ws`, `derived_from_trades`, `derived_indicator`, etc.), `source_uri`/endpoint, `source_file`, capture/import batch ID, parser/schema version
- source quality flags: `confirmed_closed`, `timestamp_confidence`, `book_state_valid`, `partial`, `provider_delayed`, `reported_only`, `measurement_method`, and null / missing reason codes where relevant.

For L2 data, retain a defined 50-level price/quantity representation (either nested bid/ask arrays or efficient long-form level records) and market-units dictionary. Provide materialized 1-minute feature rows and optional 10–30-second snapshots. Keep side and ascending/descending book order correct.

### 6.3 Manifest, coverage and honest completeness statuses

Use a durable manifest keyed by `(exchange, market_type, instrument, dataset, source, partition/date)`:

- requested period, earliest/latest observed market timestamp, expected records (if defined), actual records, unique records, detected gaps, source/archive name, byte size, SHA-256 if applicable, parser version, download attempt, last successful sync
- status: `complete_verified`, `partial`, `unavailable`, `unsupported`, `awaiting_publication`, `error`, `unverified`
- errors and next retry time, especially rate limits, missing archive/HTTP 404, expired links and parse issues.

Provide a `DATA_COVERAGE.md` (or similarly named generated report) and machine-readable CSV/Parquet/table containing **every requested exchange × market × dataset**, requested range, confirmed earliest/latest, missing intervals, percentage completeness where expected intervals are well-defined, and an unambiguous explanation for data that cannot be backfilled.

For event streams (liquidations, trades, L2 updates), don't calculate a fictional completeness percentage from an unknown expected event count. Calculate time coverage / archived-file availability / validated contiguous sequences, and state limitations. At minimum track source coverage, not only derived-indicator coverage.

### 6.4 Idempotency, merging and consistency

- Two identical runs must produce identical logical datasets and record counts, except newly published source data.
- Canonical keys depend on data type: candle `(exchange, instrument, market_type, bar_open, interval)`; settled funding `(exchange, instrument, settlement_ts)`; OI `(exchange, instrument, observation_ts, sampling_interval)`; order-book snapshots `(exchange, instrument, event_ts, sequence or unique source event ID)`; reported liquidations prefer exchange event ID else robust stable dedup fingerprint and document collision risk.
- If two sources provide same bar, compare and log mismatches; choose a documented authoritative source, retain provenance; do not blindly average or insert both as separate observations in the same canonical series.
- Do not blindly forward-fill funding, OI, order book or liquidations through large gaps. Downstream analyses must expose gaps/quality flags.
- Historic and live collectors may overlap. Merge safely; avoid changing live workflows; new history should become visible automatically to current analytics through the correct date partitions / DuckDB views.

## 7. L2 order-book performance plan (critical)

Historical L2 archives can be **very large**: importing years of both spot and perpetual full-event L2 updates from two exchanges is potentially hundreds of gigabytes or more, depending on compression, depth and cadence. Therefore:

1. Before downloading multi-year L2, **inspect representative days** from 2024, 2025 and 2026 for each actually available market; discover compressed and expanded sizes, row counts, schema and download throughput.
2. Produce a projected storage, bandwidth, CPU/time cost for the full requested range. Display exact figures from the pilot; don't invent estimates.
3. Support config flags, e.g. `--l2-mode features|snapshots|full` and `--budget-gb` with defaults chosen to avoid unapproved high-volume downloads.
4. **Default for laptop-based research:** process daily L2 archives one at a time and persist validated top-50 **1-minute or 10–30-second snapshots** plus 1-minute spread/depth indicators. Retain compressed original archive only when explicitly configured and storage permits; keep provenance/checksum even if discarded.
5. `full` mode: allow full available raw archive retention with explicit user selection, disk-space checks and resumable partition streaming. No silent change of requested resolution.
6. Order-book reconstruction must start from a valid snapshot or documented equivalent state, replay update sequences correctly and stop/mark invalid after a gap until resynchronised; do not derive spreads/depth from disconnected deltas.
7. For spot and perpetual alike, ensure `best_bid < best_ask`, non-negative quantities, correct 50-level ordering, no crossed or stale books except flagged anomalous intervals. Track freshness and staleness. Do not claim L2 is complete merely because a daily archive is present.

This deliberately separates **getting all obtainable calendar-history coverage** from **retaining every raw high-frequency message forever**. The goal is analyzable, reproducible research without making the user's laptop impractical.

## 8. CLI and operating experience

Implement/reuse a single cohesive CLI, with syntax adapted to the actual application. These commands express **required functionality**, not instructions to hardcode exact executable names if the repo already uses a CLI:

```bash
# Discovery only: no large downloads; small API probes allowed
python -m services.historical_backfill discover --from 2024-01-01

# Show sources, actual boundaries, per-dataset coverage, estimates and blockers
python -m services.historical_backfill plan --from 2024-01-01 --to latest --dry-run

# Fetch a short pilot range for every supported source, subject to a small configurable cap
python -m services.historical_backfill run --from 2024-01-01 --to 2024-01-04 --l2-mode features --budget-gb 2

# Full available history; operator chooses bandwidth/disk budget and L2 mode
python -m services.historical_backfill run --from 2024-01-01 --to latest --l2-mode features --budget-gb 50

# Re-run weekly to fetch missing/newly published partitions; preserve earlier data
python -m services.historical_backfill update --from 2024-01-01 --to latest

# Integrity and missing-coverage audit
python -m services.historical_backfill audit --from 2024-01-01

# Derived analytics regeneration for only changed date partitions
python -m services.historical_backfill indicators --changed-only
```

If it is more consistent with the repository, expose the same functions using a `scripts/backfill.py` entry point instead; **document the actual verified commands**. The CLI must support `--exchange`, `--market`, `--dataset`, `--from`, `--to`, `--dry-run`, `--resume`, `--max-download-gb/--budget-gb`, `--l2-mode`, `--force-recheck`, and readable progress/status output. Provide a clean default mode that prioritises all lightweight historical data before high-volume L2.

The first historical fetch should be **staged**:

1. Discovery / source checks (no full downloads).
2. 1–3 representative historical dates per source for schema and data quality.
3. Bulk lightweight time series (candles, funding, mark/index, OI).
4. L2 summary extraction by date/venue, with explicit volume estimates and user-controlled quota.
5. Historical liquidation/indicative funding gap report.
6. Weekly incremental mode, preserving overlapping rechecks of latest published days.

No permanent computer uptime required for weekly batch imports. Keep the existing WebSocket collectors as **live-only** tools and use them separately for eventual time-sensitive trading research.

## 9. Testing and validation

Write automated tests with realistic saved fixtures/mocks for both exchanges and actual representative archive formats. Do not make ordinary tests issue live network requests.

Required scenarios:

1. Bybit REST reverse-ordered 1-minute bars and 1,000-row pages, pagination/window boundary, start/end inclusive behavior, duplicate boundary rows, partial current candle excluded.
2. Bybit OI cursor and 5-minute frequency; detection when query ends before 2024 or stops progressing; Bybit funding-history start/end validation and variable funding interval.
3. OKX archive module discovery, SPOT instrument-ID vs SWAP instrument-family request, reverse ordering, **UTC vs UTC+8 day-file boundaries**, publication lag and expiring file URLs.
4. OKX native 1m candles / mark / index; swap contract-unit conversion using instrument metadata; historical 5m OI rolling-window truncation detection, not claiming full history.
5. Historical archive decompression and streaming, malformed/empty/truncated ZIP, failed partial `.part` download, checksum, rerun/resume, atomic commit.
6. Exchange-specific order-book reconstruction from snapshot + delta, sequence gap and restart, snapshot freshness, valid 50-level sorted book and spread/depth output.
7. Correct settled funding vs predicted/indicative field semantics; never leak final future settlement rate into a prior minute's real-time historical feature.
8. Existing locally collected liquidation data is retained; absence of historical coverage creates `unavailable` not a string of zeros.
9. Dedup and reconciliation between historical vs existing live records, provider source conflict, 2024-01-01 UTC boundary, cross-venue segregation.
10. Idempotency (two runs identical counts), gap recovery, test rerun and database/Parquet access, dashboard can query historical periods.
11. Data-quality test: expected 1,440 closed minute bars per complete UTC day for continuous BTC market (except genuine provider outages), volume non-negative, high >= low, event timestamps monotonic within partitions, no impossible L2 crossings except flagged anomalies, funding timestamps and OI intervals sensible.

A real-network smoke test may be opt-in and require no credentials. The task is **not** complete on mocked tests alone: run and document a genuine tiny Bybit and OKX sample import if network access is available. If network access is blocked, explicitly record `not live-verified` and make the CLI usable on the user's computer.

## 10. Deliverables, acceptance criteria and failure protocol

Deliver:

- Working historical source-discovery/download/import/update workflow using the actual repository architecture.
- Source adapters for all **verified accessible** routes in this spec.
- Data/source registry and explicit normalised schema + units.
- Persistent coverage manifest and `DATA_COVERAGE.md`, showing every requested series from 2024-01-01 onward and exact holes.
- Small verified samples of imported **Bybit and OKX** history, if network access permits; pilot size and totals reported.
- Repeatable `discover`, `plan`, `run`, `update`, `audit` functions and CLI commands.
- Tests and documentation changes in relevant README files and `APP_OVERVIEW.md` (leave original `MVP_PLAN.md` unchanged).
- A concise completion report: what sources were truly verified, earliest/latest records, number of rows/files, number of gaps, disk volume, reasons for missing datasets, and exact commands for the user to retrieve the rest.

**Measurable acceptance tests:**

1. Every dataset in Section 2 has a **configured source candidate** and a **verified capability/coverage outcome**, even if the outcome is `unsupported` or `not verifiable`.
2. Data imported into existing Parquet/DuckDB paths and visible to current analysis/services, with **zero duplicate canonical keys** after two identical runs.
3. No existing historical raw/data partitions are deleted or overwritten destructively; previously passing tests remain passing.
4. At least one genuine historical UTC-day sample for **each exchange** is successfully fetched, parsed, validated and queried if network allows.
5. 2024-01-01 UTC-inclusive filtering works correctly even for OKX UTC+8 archive dates.
6. An operator can see source-by-source coverage, including dates **before the earliest available data** and incomplete tail days, not falsely reported as zero activity.
7. The user can run a single documented command to import **everything currently obtainable** within configured resource limits and a second command weekly to extend coverage.
8. No historical liquidation or indicative funding data are fabricated; any unbackfillable gap is explicit.
9. L2 pilot demonstrates correct source archive parsing and 50-level reconstruction/snapshot/indicators before larger imports are attempted.
10. Complete final reporting of the portions **not** fetched (including explicit limits/cost barriers), rather than claiming 100% complete coverage when not achieved.

**When a source fails or lacks history:** Log the exact API response or archive error; mark status honestly; continue importing other datasets; do not silently replace with lower quality information. Do not request permission merely to inspect code or implement public read-only functionality, but do not trigger large expensive downloads, paid requests or resource-intensive actions without explicit user-controlled limits. If there is a conflict between this specification and actual provider behavior, **verified live response + current official documentation wins**, and document the change.

## 11. Reference URLs and source-confidence notes

**Provider/primary docs**
- Bybit V5 docs: https://bybit-exchange.github.io/docs/v5/intro
- Bybit klines: https://bybit-exchange.github.io/docs/v5/market/kline
- Bybit mark/index price: https://bybit-exchange.github.io/docs/v5/market/mark-kline and https://bybit-exchange.github.io/docs/v5/market/index-kline
- Bybit OI: https://bybit-exchange.github.io/docs/v5/market/open-interest
- Bybit funding history: https://bybit-exchange.github.io/docs/v5/market/history-fund-rate
- Bybit public perpetual trades: https://public.bybit.com/trading/BTCUSDT/
- Bybit public spot trades: https://public.bybit.com/spot/BTCUSDT/
- OKX historical data: https://www.okx.com/historical-data
- OKX API: https://www.okx.com/docs-v5/en/
- OKX Python SDK method for historical archive discovery: https://github.com/okxapi/python-okx/blob/master/okx/PublicData.py
- OKX Python SDK method for contract OI history: https://github.com/okxapi/python-okx/blob/master/okx/TradingData.py

**Additional archive/interpretation leads — must probe independently**
- Bybit-associated public historical order-book directory: https://quote-saver.bycsi.com/orderbook/linear/BTCUSDT/ (observed listing includes 2024-01-01; provenance and rights should be validated).
- Independent OKX archive-module and date handling implementation reference: https://github.com/burakoner/OKX.Api/blob/master/docs/reference/public.md
- Independent OKX rolling 5m OI observations (not provider guarantees): https://aperiodic.io/exchange-apis/okx-funding-and-open-interest-history
- Optional commercial **later**, only if genuinely necessary and authorised: https://tardis.dev/ (historical liquidations, order books and other tick data; **do not purchase as part of this task**).

**Known uncertainty, not a defect in the specification:** There is no guarantee that all the requested series have 2024–2026 **continuous** historical coverage, even when the exchange advertises archive data since before 2024. Particularly questionable: historical minute-by-minute **indicative funding**, **liquidation tick events**, **OKX 5-minute OI back to 2024**, **Bybit spot L2 2024**, and 50-level book histories without missing days. Your code must systematically discover, import and report these realities rather than asserting completeness.
