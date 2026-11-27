# Invest

Invest collects public Bitcoin spot and USDT perpetual data from Bybit and OKX. It preserves exchange payloads and receipt times, normalizes comparable records, and shows venue-level price, funding, open interest, liquidity, and reported liquidations in a local dashboard. The long-term goal is to build trustworthy data for research into liquidity and deleveraging.

## Dashboard data and backfill

Each dashboard instance shows **one venue**. It shows Bybit by default. Start it with `--venue okx` to see OKX. The Spot and Perpetual traces compare two BTC markets on that selected venue.

| Dashboard series | Bybit in this app | OKX in this app |
| --- | --- | --- |
| BTC spot and perpetual prices | Backfill one-minute candle closes | Backfill one-minute candle closes |
| One-minute returns | Calculate from backfilled candles | Calculate from backfilled candles |
| Traded volume | Backfill with candles | Backfill with candles |
| Perpetual mark price and premium | Saved live REST quotes | Saved live REST quotes |
| Perpetual open interest | Backfill five-minute observations | Saved live REST snapshots |
| Five-minute open-interest change | Calculate from backfilled open interest | Calculate from saved open-interest snapshots |
| Indicative funding | Saved live REST quotes | Saved live REST quotes |
| Settled funding | Backfill settlement records | Backfill settlement records |
| Bid-ask spread and displayed depth | Calculate from saved WebSocket books | Calculate from saved WebSocket books |
| Reported liquidations | Saved WebSocket reports | Saved WebSocket reports |
| Reported liquidation intensity | Calculate from saved reports, coverage, and perpetual turnover | Calculate from saved reports, coverage, and perpetual turnover |

The table reflects the collector's implemented backfill. OKX documents per-instrument open-interest history, which this app could integrate. Its funding history also includes a predicted field at settlement alongside the actual rate. The dashboard's indicative series uses the minute-by-minute quotes collected while running. Bybit publishes premium-index candles separately, while this dashboard calculates premium as perpetual last price divided by index price minus one. [OKX API guide](https://www.okx.com/docs-v5/en/) and [Bybit premium-index candles](https://bybit-exchange.github.io/docs/v5/market/premium-index-kline)

The dashboard recalculates charts from stored normalized observations. The collector separately saves receipt-aware live indicators in `data/<venue>/indicators/live/`. The optional `python -m api indicators --venue <venue>` command recalculates from stored observations and writes one `historical.parquet` file for export or research. Backfill retrieves exchange records. An indicator export computes from whatever inputs are already stored.

## Architecture

```mermaid
flowchart LR
    subgraph API["api/"]
        Adapters["Exchange adapters and schemas"] --> Collector["Collection"]
        Collector -->|schedules| Indicators["Indicators"]
    end
    Venue["Bybit and OKX"] --> Adapters
    CLI["python -m api"] --> Collector
    UI["ui/ dashboard"] --> Indicators
    Research["investigate/ future studies"] -.-> Indicators
    Collector --> Repo["repo/ persistence and queries"]
    Indicators --> Repo
    Repo <--> Data["data/ per-venue files"]
```

The collector requests REST data and connects to WebSocket streams through the adapters. It archives native payloads, validates normalized rows with Pydantic models, and writes venue-partitioned Parquet through the repository. The indicator module reads normalized records, aligns them by UTC time, and publishes derived values. The dashboard requests retrospective indicator rows from the API and renders them with Plotly.

Keep exchange rules in the provider packages, collection and indicators in the top-level API modules, persistence in `repo/`, and presentation in `ui/`. The top-level API modules coordinate storage, the provider adapters handle venue-specific behavior, and the dashboard reads from `api.indicators`.

## Project structure

```text
Invest/
  api/
    bybit/
    okx/
  repo/
  ui/
  investigate/
    forced_deleveraging/
  trade/
  data/
  tests/
```

| Directory | Guide |
| --- | --- |
| `api/` | [Collection, indicators, and provider schemas](api/README.md), with [Bybit](api/bybit/README.md) and [OKX](api/okx/README.md) contracts |
| `repo/` | [Storage and query interfaces](repo/README.md) |
| `ui/` | [Dashboard and chart conventions](ui/README.md) |
| `investigate/` | [Research workflow](investigate/README.md) and the [deleveraging hypothesis](investigate/forced_deleveraging/README.md) |
| `trade/` | [Reserved trading boundary](trade/README.md) |
| `data/` | [Local layout, archives, and test runs](data/README.md) |
| `tests/` | [Test map and validation workflow](tests/README.md) |

## Run the application

From the repository root in PowerShell, use Python 3.11 or newer.

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -m pip check
.venv/Scripts/python -m api
```

Collection starts both venues and runs until Ctrl+C. Public feeds require no API keys. Use `--venue bybit` or `--venue okx` to select one venue. Use one writer per venue and data root. Start a second terminal to run the local dashboard.

```powershell
.venv/Scripts/python -m ui.dashboard
```

Open `http://127.0.0.1:8050`. The dashboard defaults to Bybit. Use `--venue okx` to view stored OKX data. The collector must stay running to capture order books, liquidation reports, and OKX open-interest snapshots.

For a bounded live check, direct both commands to the same isolated data root.

```powershell
.venv/Scripts/python -m api --venue okx --duration 180 --data-dir data/_runs/smoke/current
.venv/Scripts/python -m ui.dashboard --venue okx --data-dir data/_runs/smoke/current
```

For maintenance, `python -m api rest --once` polls each selected REST feed once. The [API guide](api/README.md#collection-and-indicators) describes historical collection and exports. For research, export receipt-aware indicators with `.venv/Scripts/python -m api indicators --venue bybit` and follow the [research guide](investigate/README.md) for data selection and alignment. Research analysis is future work.

```powershell
.venv/Scripts/python -m pytest
```

## Development and documentation

Reuse existing adapters, schemas, storage helpers, and API entry points. Preserve public commands, stored schemas, receipt timestamps, and raw references. Validate behavior with offline fixtures, then use an isolated root for public live checks. Update the relevant guides alongside changes to behavior, interfaces, or conventions.

Start agent work at [AGENTS.md](AGENTS.md). Refer to [APP_OVERVIEW.md](APP_OVERVIEW.md) for implemented behavior, supported feeds, storage timing, and validation evidence. [MVP_PLAN.md](MVP_PLAN.md) records the consolidated scope and acceptance criteria.
