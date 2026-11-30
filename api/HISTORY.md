# BTC historical backfill

The batch command uses public Bybit and OKX history endpoints and archives. It defaults to BTC/USDT spot and the USDT-margined BTC perpetual from 1 January 2024 UTC through the latest closed minute.

The importer lives in [history/](history/), with the venue adapters under [history/sources/](history/sources/). Imported observations go to the selected data root alongside live data. Manifests, reports, and temporary downloads go under `_history/` in that data root.

## Run and update

From the repository root in PowerShell, use the same data root on every production run.

```powershell
.venv/Scripts/python -m api history discover
.venv/Scripts/python -m api history plan --dataset orderbook --dry-run
.venv/Scripts/python -m api history run --from 2024-01-01 --to 2024-01-04 --data-dir data/_runs/history/check
.venv/Scripts/python -m api history run --from 2024-01-01 --to latest
.venv/Scripts/python -m api history update --from 2024-01-01 --to latest
.venv/Scripts/python -m api history audit --from 2024-01-01
.venv/Scripts/python -m api history indicators --changed-only
```

`discover` probes the requested boundaries and samples archives. `plan` lists archive metadata across the selected range and inspects bounded prefixes. Both write discovery and coverage reports. `run` scans the canonical partitions and fills missing periods. `update` also rechecks three days near both the last stored REST observation and the end of the request and retries newly published files. The dashboard reads the new partitions on its next query. The indicator command materializes retrospective results for changed UTC days and their following days.

`--from` is inclusive and `--to` is exclusive. Use UTC dates or whole-minute timestamps. `--exchange bybit|okx`, `--market spot|linear` and `--dataset` are repeatable. A run resumes by default. `--force-recheck` refetches covered periods to surface source differences. The default per-run budget is 2 decimal GB. The importer counts REST JSON payload bytes and streamed archive bytes. Catalog requests and bounded prefix probes are separate. Archive imports are one file at a time.

For OKX 5-minute open interest, run more frequently than its approximately five-day window if you want continuous coverage.

```powershell
.venv/Scripts/python -m api history update --exchange okx --dataset open_interest
```

### Order books and optional tick trades

Review the catalog plan before choosing a budget. Select the same archive options on subsequent updates.

```powershell
.venv/Scripts/python -m api history run --dataset orderbook --l2-mode features --budget-gb 50
.venv/Scripts/python -m api history update --dataset orderbook --l2-mode features --budget-gb 50
.venv/Scripts/python -m api history run --dataset trades --budget-gb 5
```

`features` stores the top 50 bids and asks each minute. `snapshots` stores the same state every 20 seconds by default, configurable with `--snapshot-seconds 10|20|30`. `full` also retains the validated compressed original and requires an explicit budget. Each mode reads all updates in a selected file so it can reconstruct state. The default is `off`. Tick imports require `--dataset trades` or `--include-trades`; OKX perpetual trade size is stored in native contracts. A capped run can stop before the next file. Rerunning skips previously completed work.

## Source and data dictionary

| Canonical dataset | Source and meaning |
| --- | --- |
| `candles` | Confirmed one-minute spot and perpetual trade OHLC, BTC volume and USDT turnover. Bybit and OKX REST are primary. OKX module 2 supplies fallback bars with confirmed status. The UTC+8 files can cross UTC partition boundaries. |
| `mark_candles`, `index_candles` | Perpetual mark and BTC/USDT index one-minute OHLC in USDT per BTC. Uses the applicable historical REST endpoints. OKX index requests use `BTC-USDT`. |
| `open_interest` | Five-minute observations in BTC. Bybit cursor history and OKX contract history use venue-normalized BTC values. Raw responses retain the original units. |
| `funding` | Timestamped realized/settled decimal funding. Bybit uses REST history. OKX uses monthly module 3 and supplements the rolling tail with REST `realizedRate`. Coverage flags intervals beyond eight hours for review and has no fixed expected settlement count. |
| `orderbook` | Bybit public 200/500-level files and OKX modules 6/4. Keep the exchange update time and sampling time distinct. Book replay requires a snapshot, checks available sequencing and gaps, enforces freshness and positive uncrossed prices, and keeps the best 50 levels per side in BTC. OKX perpetual contract size is checked against historical contract/BTC candle volume pairs across each day. Legacy OKX files with no sequence IDs remain partial. |
| `trades` | Optional exchange prints with stable trade ID, price, size, unit and side. Uses Bybit daily linear or monthly spot files and OKX module 1. |
| `ticker`, `indicative_funding`, `liquidations` | Historical public replay was not established. Audits include the live records and subscription coverage already present in the selected data root. |

Bars are keyed by their opening time and represent the following closed minute. Funding and OI use the exchange settlement and observation timestamps. Archive and REST import times are stored as receipt time. The raw reference links to the REST payload or archive receipt containing its name, URI, SHA-256, import time and version. The full mode retains the compressed file by checksum. Canonical storage uses the existing venue, market, symbol, dataset, UTC date and record ID. A historical conflict keeps the existing value and reports the conflicting key. Tick prints are never inserted into the ticker feed.

Retrospective premium uses the live last/index pair when available. For a historical minute it can use the perpetual trade candle close divided by the same-minute index candle close, minus one. Returns are arithmetic close-to-close changes. Spread is best ask minus best bid. Depth is the BTC quantity summed on each sampled side. Historical import time does not become a synthetic point-in-time receipt, so ordinary receipt-aware indicator exports retain their original timing rules. The retrospective chart uses historical order books and mark/index bars where available.

## Run timing

The final terminal line of a `run` or `update` shows the total elapsed time. The same line appears when the download budget stops the run or you press Ctrl+C.

## Coverage and storage

Open `<data-dir>/_history/DATA_COVERAGE.md` and `coverage.csv` after a run. The CSV has exact UTC gap intervals and expected slot counts where defined. The manifest records attempts per source and partition, row counts, timestamps, checksum, byte size, conflicts and retry timing. `sources.json` contains boundary probes, file counts, and archive size estimates. Archive time coverage and book sample coverage do not establish that every exchange event was published.

Bybit’s spot book catalog began on 29 April 2025 in the discovery run. Bybit archive estimates use sampled file sizes where its listing has no size metadata. OKX uses catalog sizes. Archive prefixes support approximate expansion, transfer, and replay-time estimates. The full archived payload can be many times larger than retained top-50 Parquet, and full-range archive budgets can span multiple runs. Missing files close to the source’s publication date are flagged as awaiting publication.

[Bybit REST docs](https://bybit-exchange.github.io/docs/v5/intro) · [Bybit market data](https://www.bybit.com/en/derivative-activity/history-data) · [OKX V5 docs](https://www.okx.com/docs-v5/en/) · [OKX archive portal](https://www.okx.com/historical-data)


## Live validation

Isolated runs on 28 November 2026 returned the following data. All timestamps are UTC.

| Series | Observed coverage and counts |
| --- | --- |
| Trade OHLCV, mark and index | 1–3 January 2024. Each of eight series has 4,320 closed bars and zero minute gaps. The retrospective dashboard returned 4,320 rows per venue. An identical candle rerun downloaded zero bytes. |
| Bybit 5m open interest | 1 January 2024 00:00 through 3 January 23:55, 864 observations and zero five-minute gaps in the pilot. |
| OKX 5m open interest | 23 November 2026 11:40 through 28 November 11:30, 1,439 imported observations. The start-of-2024 probe was empty at both 5m and 1D UTC. |
| Settled funding | 1 January 2024 00:00 through 28 November 2026 08:00 on both venues, 3,188 settlements each and no gap longer than eight hours. OKX used 34 monthly files plus the REST tail. All 93 timestamps that overlapped one October 2026 archive with REST matched `realizedRate`. |
| Bybit perpetual trades | 849,355 prints for 1 January 2024 from one daily file. The Bybit spot monthly header and rows were validated in a bounded prefix. |
| OKX perpetual trades | 551,817 prints for 1 January 2024 from two UTC+8 files. |

Live book pilots consumed 746.7 MB of compressed archives across the four successfully parsed days. DuckDB queries verified 50 levels per side, positive spread, and positive bid and ask depth for every emitted sample.

| Series and UTC day | Compressed / expanded | Source messages | Top-50 minutes | Evidence |
| --- | ---: | ---: | ---: | --- |
| Bybit spot, 1 January 2026 | 28.2 MB / 183.7 MB | 424,195 | 1,440 | Sequence verified |
| Bybit perpetual, 1 January 2024 | 212.7 MB / 1.22 GB | 863,995 | 1,440 | Sequence verified |
| OKX spot, 1 January 2024 | 129.5 MB / 994.6 MB | 4,590,782 | 1,440 | Legacy file lacks sequences |
| OKX perpetual, 1 January 2024 | 376.3 MB / 2.98 GB | 7,198,245 | 1,439 | Legacy file lacks sequences and starts after the first minute. Historical candle volumes imply 0.01 BTC per contract across the sample day. |

The Bybit and OKX perpetual pilots took 143 and 290 seconds respectively to replay after download. The retained Parquet files were 0.61–1.40 MB per tested market-day. Early OKX module 2 samples contained only unconfirmed rows, so the verified January trade bars came from historical REST. Bybit book files use the documented Bybit message shape. Archive provenance beyond the public host remains unverified.

The complete validation inventory and exact gaps are in the generated `data/_runs/history/DATA_COVERAGE.md` and `coverage.csv`.



The full L2 catalog plan identified an estimated 974.7 GB compressed, 6.88 TB expanded and 3.48 GB of minute Parquet at the sampled densities. The OKX figures use catalog metadata. The Bybit figures extrapolate sampled archive sizes. Full L2 imports remain budgeted operator runs.
