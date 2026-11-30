# Invest

Invest collects public Bitcoin spot and USDT perpetual data from Bybit and OKX. It preserves exchange payloads and receipt times, normalizes comparable records, and shows venue-level price, funding, open interest, liquidity, and reported liquidations in a local dashboard. The long-term goal is to build trustworthy data for research into liquidity and deleveraging.

## Historical backfill

Run `python -m api history run` to fetch lightweight BTC history since 1 January 2024 UTC. Run `python -m api history update` against the same data directory to fill gaps and extend coverage. The [history guide](api/HISTORY.md) has discovery, audit, and budgeted order-book commands.

## Dashboard data and backfill

Each dashboard instance shows **one venue**. It shows Bybit by default. Start it with `--venue okx` to see OKX. The Spot and Perpetual traces compare two BTC markets on that selected venue.

| Dashboard series | Bybit in this app | OKX in this app |
| --- | --- | --- |
| BTC spot and perpetual prices | Backfill one-minute candle closes | Backfill one-minute candle closes |
| One-minute returns | Calculate from backfilled candles | Calculate from backfilled candles |
| Traded volume | Backfill with candles | Backfill with candles |
| Perpetual mark price and premium | Historical mark/index bars plus trade closes, or live REST quotes | Historical mark/index bars plus trade closes, or live REST quotes |
| Perpetual open interest | Backfill five-minute observations | Backfill the rolling five-minute window and keep live snapshots |
| Five-minute open-interest change | Calculate from stored observations | Calculate from stored observations |
| Indicative funding | Saved live REST quotes | Saved live REST quotes |
| Settled funding | Backfill settlement records | Backfill settlement records |
| Bid-ask spread and displayed depth | Calculate from saved live or budgeted historical books | Calculate from saved live or budgeted historical books |
| Reported liquidations | Saved WebSocket reports | Saved WebSocket reports |
| Reported liquidation intensity | Calculate from saved reports, coverage, and perpetual turnover | Calculate from saved reports, coverage, and perpetual turnover |

The batch importer writes to the same venue partitions as live collection. The dashboard?s indicative series uses minute-by-minute quotes captured while running. The retrospective premium can also use the perpetual trade and index closes from the same minute. See the [source and data dictionary](api/HISTORY.md#source-and-data-dictionary).

The dashboard recalculates charts from stored normalized observations. The collector separately saves receipt-aware live indicators in `data/<venue>/indicators/live/`. The optional `python -m api indicators --venue <venue>` command recalculates from stored observations and writes one `historical.parquet` file for export or research. Backfill retrieves exchange records. An indicator export computes from whatever inputs are already stored.

## Architecture

```mermaid
flowchart LR
    subgraph API["api/"]
        Shared["Shared venue requests and schemas"] --> Collector["Live collection"]
        Shared --> History["Historical backfill"]
        Collector -->|schedules| Indicators["Indicators"]
    end
    Venue["Bybit and OKX"] --> Shared
    CLI["python -m api"] --> Collector
    CLI --> History
    UI["ui/ dashboard"] --> Indicators
    Research["investigate/ future studies"] -.-> Indicators
    Collector --> Repo["repo/ persistence and queries"]
    History --> Repo
    Indicators --> Repo
    Repo <--> Data["data/ per-venue files"]
```

The collector requests REST data and connects to WebSocket streams through the adapters. It archives native payloads, validates normalized rows with Pydantic models, and writes venue-partitioned Parquet through the repository. The indicator module reads normalized records, aligns them by UTC time, and publishes derived values. The dashboard requests retrospective indicator rows from the API and renders them with Plotly.

Live collection runs through `api/live/`, and batch imports run through `api/history/`. Each has its own `sources/` directory. Both share venue requests in `api/venues/` and write through `repo/`. The live collector, historical workflow, and dashboard use `api/indicators/` to calculate indicators.

## Project structure

```text
Invest/
  api/
    live/
      sources/
        bybit/
        okx/
    history/
      sources/
    indicators/
    venues/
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
| `api/` | [Collection, indicators, and provider schemas](api/README.md), with [Bybit](api/live/sources/bybit/README.md) and [OKX](api/live/sources/okx/README.md) contracts |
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

Open `http://127.0.0.1:8050`. The dashboard defaults to Bybit. Use `--venue okx` to view stored OKX data. The live collector captures indicative quotes and liquidation reports while running. Historical books and rolling OKX open interest are also available through the batch importer where the providers publish them.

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
