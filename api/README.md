# Market data API

This package owns exchange integrations, collection, and indicator calculation. Provider packages define native requests and normalization rules. The collector and indicator modules use the [repository](../repo/README.md) for persistence and provide data to the [dashboard](../ui/README.md).

| File | Responsibility |
| --- | --- |
| [__init__.py](__init__.py) | Registers the provider modules in `PROVIDERS`. |
| [client.py](client.py) | Builds HTTP clients, retries requests, and reconnects WebSocket sessions. Each response is passed through the caller's archive callback. |
| [schema.py](schema.py) | Defines shared Pydantic records, Unix timestamp conversion, and compatible Arrow types. |
| [order_book.py](order_book.py) | Applies price levels, rejects invalid books, and prepares normalized top-of-book levels. The providers own sequencing and snapshot rules. |
| [__main__.py](__main__.py) | Routes `python -m api` to collection and `python -m api indicators` to exports. |
| [collection.py](collection.py) | `MarketCollector.run()` schedules REST polls, WebSocket streams, and live indicator publication. `collect_rest()` and `collect_stream()` coordinate archiving, decoding, validation, and persistence. |
| [indicators.py](indicators.py) | `calculate()` aligns normalized feeds. `load_indicators()` reads a venue, `publish_minute()` stores live results, `export_indicators()` writes historical results, and `dashboard_indicators()` supplies the UI. |

Keep provider-native fields and channel behavior in the provider package. For a new venue, follow the existing REST feed, stream factory, and `OUTPUT_MODELS` interfaces and register the provider. Reuse transport and shared schema helpers. Include mocked endpoint, schema, and stream tests and update the contract before a bounded public check. Provider-specific availability, rate limits, and historical windows still apply.

## Collection and indicators

Use `python -m api rest --once` for one round of REST polling. Use `python -m api rest --venue <venue> --backfill-start <past-UTC> --backfill-end <past-UTC>` to backfill a range that includes the start and excludes the end. Historical feed availability depends on the venue. Use an isolated data root while a collector is writing to the same venue.

Run `python -m api indicators --venue <venue>` to export receipt-aware calculations from stored data. Reuse `MarketCollector` for scheduling, the normalized schemas for indicator inputs, and repository helpers for file access. Use fixture-based pipeline and indicator tests for changes. Preserve null inputs and distinguish reported liquidations from connection coverage.

## Provider inventory

| Source | Configured markets | Feed catalog and request/response schemas |
| --- | --- | --- |
| Bybit | BTC/USDT spot and USDT perpetual | [Bybit data contract](bybit/README.md) |
| OKX | BTC/USDT spot and USDT perpetual | [OKX data contract](okx/README.md) |

The provider contracts describe the fields this collector uses. The raw archives retain additional fields sent by the exchange. Each provider's `schema.py` exposes `OUTPUT_MODELS`, a mapping from dataset name to Pydantic class. The classes define and validate normalized output fields. They describe the field meanings, units, and clocks, and the collector derives the Parquet columns from them. Common models live in [schema.py](schema.py).

```python
from api.okx.schema import OUTPUT_MODELS

model = OUTPUT_MODELS["liquidations"]
print(model.model_fields["side"].description)
schema = model.model_json_schema()
```

## Where the data goes

These paths are relative to the root selected by `--data-dir`, which defaults to `data/`.

| Path | File contents |
| --- | --- |
| `<venue>/raw/<market>-<symbol>/<dataset>/<UTC-receipt-date>/<id>.jsonl.gz` | A gzip-compressed JSON line with `received_timestamp_utc` and `payload`. For REST, `payload` is the response body decoded as JSON, or a `{status, body}` object for a non-JSON response. Responses that fail validation can still be present here. |
| `<venue>/raw/<market>-<symbol>/orderbook/<UTC-receipt-date>/<id>.jsonl.gz` | The same envelope with a WebSocket batch as `payload`. Each item is `{received, message}`, with an ISO 8601 UTC receipt timestamp and the native message. The batch can hold book updates, acknowledgments, heartbeats, and perpetual liquidation messages. Reconstructing a sampled book may also require earlier batches. |
| `<venue>/processed/<market>-<symbol>/<dataset>/<UTC-exchange-date>/records.parquet` | Typed observations produced by the provider adapter. Each file belongs to one venue, market, instrument, dataset, and UTC date. |
| `<venue>/indicators/live/<UTC-minute-close-date>/records.parquet` and `<venue>/indicators/historical.parquet` | Derived minute-level indicators. The live collector writes daily files, and the export command writes `historical.parquet`. See [indicator calculations](indicators.py) and the [application overview](../APP_OVERVIEW.md#storage-and-timing). |

## Normalized observation schema

Each processed dataset has these columns followed by the fields in its provider contract. Prices use USDT per BTC, quantities use BTC, notionals use USDT, and rates are decimal fractions unless the provider contract specifies otherwise.

| Column | Parquet type | Meaning |
| --- | --- | --- |
| `exchange` | string | `bybit` or `okx`. |
| `market_type` | string | `spot` or `linear` (USDT perpetual). |
| `symbol` | string | `BTCUSDT` for both venues. Native instrument IDs remain in the provider contracts and payloads. |
| `dataset` | string | The dataset name used in the processed path. |
| `exchange_timestamp_utc` | timestamp in milliseconds, UTC | Dataset clock, such as the opening time of a candle or the time of a liquidation. See each provider contract for the source field. |
| `received_timestamp_utc` | timestamp in milliseconds, UTC | Local receipt clock. The synthetic liquidation coverage row uses the sampling time. |
| `raw_ref` | string | Raw archive path relative to the selected data root. |
| `record_id` | string | Upsert key within the venue, instrument, dataset, and UTC date partition. The provider contract describes how it is formed. |
| `schema_version` | int16 | Currently `1`. |
| `complete` | boolean | Published rows passed collection checks. Feed readers select complete rows. |

REST measures add `float64` columns. The WebSocket outputs use these shared schemas.

| Dataset | Added columns | Meaning |
| --- | --- | --- |
| `orderbook` | `bids`, `asks` each a list of structs with `price` and `size_btc` (float64); `update_id`, `sequence` (int64); `sample_timestamp_utc` (UTC timestamp in milliseconds) | Up to 50 levels per side, highest bid first and lowest ask first. Sample time is separate from the latest applied book update's exchange and receipt times. The sample timestamp in ISO 8601 form is the record ID. |
| `liquidations` | `side` (string); `size_btc`, `bankruptcy_price`, `reported_notional_usdt` (float64) | One row per normalized report. `reported_notional_usdt` is the reported price times the BTC quantity. Interpret `side` according to its provider contract because the venues report different side concepts. |
| `liquidation_coverage` | `coverage_start_utc` (UTC timestamp in milliseconds) | Collector-generated interval. The common exchange and receipt timestamps are its end. The interval end in ISO 8601 form is the record ID. Coverage describes an active subscription. It cannot establish total market liquidations. |

## Read one venue at a time

```python
from repo.market_data import load_feed

bybit_candles = load_feed("data", "spot", "candles", venue="bybit", symbol="BTCUSDT")
okx_candles = load_feed("data", "spot", "candles", venue="okx", symbol="BTCUSDT")
```

For comparison, align observations on the appropriate event clock and retain venue identity. For example, join candle series by market, symbol, and candle opening time. Use the receipt clock for point-in-time analysis. Provider-specific quotes may be bundled in one dataset or split across several datasets.
