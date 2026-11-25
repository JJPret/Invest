# BTC Spot & Perpetual Market Research — MVP Plan

## 1. Objective

Build a reliable, historical dataset and a small dashboard to research **Bitcoin market fragility**: whether derivatives positioning, funding, liquidity, and forced liquidations are associated with subsequent price continuation or reversal.

**Scope:** Research infrastructure only. No live trading, leverage, execution bot, predictive model, or claims of trading edge in the MVP.

## 2. Markets and instruments

- **Exchange:** Bybit (one venue initially)
- **Spot:** `BTCUSDT` (`category=spot`)
- **USDT-margined perpetual:** `BTCUSDT` (`category=linear`)

The two products share a symbol but must be distinguished by `category` and market type in every record.

## 3. MVP indicators

| Indicator | Calculation / interpretation | Required inputs |
| --- | --- | --- |
| Perpetual premium | `(perp_price / index_price) - 1` | Perpetual trade/last price; index price |
| Open interest change | `(OI_t / OI_(t-h)) - 1`; use consistent contract/BTC units | Perpetual open interest over time |
| Funding rate | Current indicative funding **and** final settled funding (as separate fields) | Perpetual ticker; funding history |
| Bid–ask spread | `best_ask - best_bid`; also spread in basis points | Spot and perpetual L2 books |
| Displayed market depth | Sum of displayed bids/asks, recorded by level and optionally within a defined price band | Spot and perpetual L2 books |
| Liquidation intensity | Observed liquidation notional / same-window perpetual trading volume | Reported liquidation stream; perp volume |

**Context variables:** Spot/perp prices, 1-minute returns and traded volume; perpetual mark price. For liquidation intensity, label values **reported/observed**, not total market liquidations.

## 4. Data feeds and cadence

Official documentation: https://bybit-exchange.github.io/docs/v5/intro

| Dataset | Bybit source | Frequency / storage |
| --- | --- | --- |
| Spot and perp OHLCV | REST `GET /v5/market/kline` (categories `spot`, `linear`) | 1-minute bars |
| Perp last/mark/index price and indicative funding | REST `GET /v5/market/tickers` (`linear`) | Poll every 1 minute |
| Perpetual open interest | REST `GET /v5/market/open-interest` | 5-minute series; supplement with live readings if desired |
| Final funding rate | REST `GET /v5/market/funding/history` | Poll after each funding settlement; store settlement time |
| Spot L2 order book | **Spot** WebSocket `orderbook.50.BTCUSDT` | Apply snapshots/deltas; store reconstructed book every 10–30 sec |
| Perp L2 order book | **Linear** WebSocket `orderbook.50.BTCUSDT` | Apply snapshots/deltas; store reconstructed book every 10–30 sec |
| Perpetual liquidations | **Linear** WebSocket `allLiquidation.BTCUSDT` | Preserve every reported event |

**Implementation notes:** Use distinct Spot and Linear WebSocket connections; confirm actual channel availability, rate limits, interval and funding settlement conventions in live documentation before coding. Order-book streams require correct snapshot/delta reconciliation and reconnect recovery. Preserve raw liquidation payloads: reported prices/notionals are subject to exchange-specific conventions and completeness limits.

## 5. Architecture and storage

- **Language:** Python
- **REST:** `httpx` or `requests`
- **WebSockets:** `websockets`
- **Raw event archive:** Compressed JSONL, append-only, separated by feed/date
- **Processed analytical data:** Parquet partitioned by date, venue, instrument and dataset
- **Queries / transformations:** DuckDB and Python
- **Dashboard:** Plotly (small, aligned time-series views)
- **Initial deployment:** Local machine

```text
btc-research/
├── MVP_PLAN.md
├── README.md
├── requirements.txt
├── collectors/
│   ├── rest.py
│   └── websocket.py
├── analytics/
│   └── indicators.py
├── dashboard/
│   └── app.py
├── data/
│   ├── raw/            # gitignored
│   └── processed/      # gitignored
└── research.duckdb     # gitignored
```

### Minimum fields for each stored observation

- `exchange` (e.g. `bybit`), `market_type` (`spot` or `linear`), `symbol`, `dataset`
- `exchange_timestamp_utc` and `received_timestamp_utc`
- Original exchange message or immutable raw payload reference
- Dataset-specific numeric values, units and version/schema metadata
- Where relevant: order-book snapshot/delta sequence identifiers and connection/recovery metadata

**Quality rules:** Use UTC; preserve raw payloads; never turn missing observations into zeros; log API errors, reconnects, sequence gaps and resynchronisations; avoid double-counting duplicate events. Exclude corrupted intervals from analysis until repaired.

## 6. Build sequence

- [ ] **Phase 1 — Project setup:** Python environment, dependencies, `.gitignore`, config, logging, directory structure.
- [ ] **Phase 2 — REST ingestion:** Collect spot/perp candles, perp ticker (last/mark/index/indicative funding), open interest and settled funding. Persist raw JSONL and processed Parquet.
- [ ] **Phase 3 — WebSocket ingestion:** Reconstruct and sample **both** L2 order books; separately archive reported perp liquidation events. Implement reconnect + resync.
- [ ] **Phase 4 — Indicators:** Compute premium, OI change, funding, spreads, displayed depth and liquidation intensity; align to a common time axis, while retaining native event timestamps.
- [ ] **Phase 5 — Minimal dashboard:** Show BTC price/returns, premium, OI, funding, spot/perp spread/depth and observed liquidations in aligned charts.
- [ ] **Phase 6 — First research question:** Examine whether sharp OI declines, observed liquidations and thinning liquidity precede continuation or reversal at 4h and 24h horizons. This is exploratory, not a validated trading signal.

## 7. Definition of done

- Collectors can run continuously and recover from normal interruptions.
- Raw data and computed indicators survive process restarts and are queryable by UTC timestamp.
- Both spot and perp order-book snapshots can be reconstructed and checked for crossed/invalid books.
- Each metric has a reproducible formula, unit, timestamp convention and completeness flag.
- Dashboard displays all six indicator groups and price/volume context.
- No trade execution or prediction features have been added.

## 8. Explicitly out of scope

Other coins, extra exchanges, coin-margined perpetuals, dated futures, options IV/skew, options trading, funding z-scores, OI intensity, Amihud proxy, composite deleveraging scores, order execution, backtesting engine, machine learning, cloud infrastructure and live alerts.

These can be reconsidered after the dataset and core indicators are validated.
