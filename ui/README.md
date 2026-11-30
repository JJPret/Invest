# Dashboard

The UI serves a local Plotly dashboard for one selected venue. Rendering, UTC date controls, refresh, and empty/error states live here. The [indicator API](../api/README.md#collection-and-indicators) supplies market rows and owns calculation and data access.

| File | Responsibilities and interfaces |
| --- | --- |
| [dashboard.py](dashboard.py) | `main()` starts the HTTP server. `handler(root, venue)` serves the page, Plotly JavaScript, and the `/figure` endpoint. |
| [charts.py](charts.py) | `PANELS` defines measure names and units. `figure()` converts indicator rows into linked UTC Plotly charts. |
| [components.py](components.py) | HTML, browser controls, and requests for refreshed figures. |

Use `python -m ui.dashboard --venue okx` with stored OKX observations. Use the same `--data-dir` as the collector and configure `--port` when running multiple local instances. Chart changes should reuse the panel definitions, respect gaps and UTC ranges, and keep the status and empty states useful. Calculation changes belong in `api/indicators/` and need indicator tests.

Use dashboard tests for trace values and filters and pipeline tests for the request path. The server is bound to localhost and refreshes every minute. Each instance shows one venue, with Bybit as the default. Charts are calculated from normalized observations. See the [dashboard data and backfill table](../README.md#dashboard-data-and-backfill) for source-specific history.

Historical imports are available through the same date controls. Reference-price bars and historical book samples are used in retrospective charts when they cover the selected minute. See the [historical price and timing rules](../api/HISTORY.md#source-and-data-dictionary).
