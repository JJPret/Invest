# Bybit data contract

The collector uses public V5 feeds for `BTCUSDT`. The native request `category` is `spot` for spot and `linear` for the USDT perpetual. Both use normalized symbol `BTCUSDT`, stored under `data/bybit/` by default. See the [shared file and Parquet schemas](../../../README.md).

## REST requests and response mapping

Send an unauthenticated `GET` to `https://api.bybit.com` with the path and query parameters below. Every request includes `symbol=BTCUSDT` and the listed category. The parser expects `retCode: 0`, top-level `time` in Unix milliseconds, and data in `result.list`. The table lists the fields the collector reads. Numeric values in the native rows are generally strings.

| Dataset and category | Path and additional query parameters | Polling | Native response to normalized columns |
| --- | --- | --- | --- |
| `candles`, `spot` and `linear` | `/v5/market/kline` with `interval=1&limit=200` | 60 seconds | Each row is `[startTime, openPrice, highPrice, lowPrice, closePrice, volume, turnover]`. `startTime` is the candle open in Unix milliseconds. The remaining positions become `open`, `high`, `low`, `close`, `volume_btc`, and `turnover_usdt`. A row becomes eligible 60 seconds after its open, measured against the response's `time`. [Bybit kline](https://bybit-exchange.github.io/docs/v5/market/kline) |
| `ticker`, `linear` | `/v5/market/tickers` | 60 seconds | Each object includes `symbol`, `lastPrice`, `markPrice`, `indexPrice`, and `fundingRate`. They supply `last_price`, `mark_price`, `index_price`, and `indicative_funding`. The exchange clock is the response's `time`. [Bybit tickers](https://bybit-exchange.github.io/docs/v5/market/tickers) |
| `open_interest`, `linear` | `/v5/market/open-interest` with `intervalTime=5min&limit=200` | 300 seconds | `timestamp` is the exchange clock. `openInterest` becomes `open_interest_btc`. `result.nextPageCursor` is read during backfill. [Bybit open interest](https://bybit-exchange.github.io/docs/v5/market/open-interest) |
| `funding`, `linear` | `/v5/market/funding/history` with `limit=200` | 60 seconds | Each object includes `symbol` and `fundingRate`, which becomes `settled_funding`. `fundingRateTimestamp` is the settlement time. [Bybit funding history](https://bybit-exchange.github.io/docs/v5/market/history-fund-rate) |

The REST record ID is the exchange timestamp in milliseconds rendered as a string. For `ticker` it is the integer Unix minute rendered as a string, so each minute has one stored ticker row.

**Backfill inputs.** The collector accepts past UTC start and end times and keeps records in `[start, end)`. Candles send `start` and `end` in Unix milliseconds. Open interest and funding send `startTime` and `endTime`. Open interest follows `nextPageCursor` with the `cursor` parameter. Candles and funding page backward by moving the end to just before the oldest returned timestamp.

Illustrative response to `GET /v5/market/kline?category=spot&symbol=BTCUSDT&interval=1&limit=200`:

```json
{
  "retCode": 0,
  "time": 1795773660000,
  "result": {
    "category": "spot",
    "symbol": "BTCUSDT",
    "list": [["1795773600000", "61000", "61050", "60990", "61020", "2", "122040"]]
  }
}
```

## WebSocket requests and response mapping

| Connection | URL | Subscription message |
| --- | --- | --- |
| Spot | `wss://stream.bybit.com/v5/public/spot` | `{"op":"subscribe","args":["orderbook.50.BTCUSDT"]}` |
| Perpetual | `wss://stream.bybit.com/v5/public/linear` | `{"op":"subscribe","args":["orderbook.50.BTCUSDT","allLiquidation.BTCUSDT"]}` |

| Topic or event | Native response fields used | Processed output |
| --- | --- | --- |
| `orderbook.50.BTCUSDT` | Top-level `topic`, `type` (`snapshot` or `delta`), `cts` when present and `ts` as fallback, and `data` with `b`, `a`, `u`, and `seq`. Each bid or ask is `[price, quantity]`. A zero quantity deletes a level. | `orderbook` in both markets. Exchange time uses `cts` or `ts`, `u` supplies `update_id`, and `seq` supplies `sequence`. Quantity is stored in BTC. The adapter samples the reconstructed book every 20 seconds by default. [Bybit order book](https://bybit-exchange.github.io/docs/v5/websocket/public/orderbook) |
| `allLiquidation.BTCUSDT` | Top-level `topic` and a `data` array. Each element has `T` (event milliseconds), `s` (symbol), `S` (liquidated position side), `v` (executed size), and `p` (bankruptcy price). For this feed, `Buy` identifies a liquidated long. | `liquidations` in `linear`. `T` is exchange time, `S` becomes `side`, `v` becomes `size_btc`, and `p` becomes `bankruptcy_price`. The record ID uses a hash of the full native batch and the event's index. [Bybit liquidation feed](https://bybit-exchange.github.io/docs/v5/websocket/public/all-liquidation) |
| Successful linear subscription | A response with `op="subscribe"` and `success=true`. | The collector starts `liquidation_coverage` at acknowledgment receipt and publishes sampled intervals. This dataset is generated locally. |

Illustrative native order-book snapshot:

```json
{
  "topic": "orderbook.50.BTCUSDT",
  "type": "snapshot",
  "ts": 1795773660010,
  "cts": 1795773660005,
  "data": {"s": "BTCUSDT", "b": [["61019", "0.5"]], "a": [["61021", "0.8"]], "u": 301, "seq": 9001}
}
```

All WebSocket messages for each connection are archived together under `raw/<market>-BTCUSDT/orderbook/`. Processed liquidation events have their own dataset under `processed/linear-BTCUSDT/liquidations/` and point back to those stream batches.

The [Pydantic output models](schema.py) cover every processed dataset above. `BybitTicker` defines the bundled price and funding fields, and `BybitLiquidation` describes the position-side meaning of `side`. Use `OUTPUT_MODELS[dataset].model_json_schema()` to inspect the fields.

## Adapter development

[rest.py](rest.py) configures feeds, HTTP calls, and pagination. [schema.py](schema.py) maps decoded messages into described output models. [websocket.py](websocket.py) handles Bybit subscription messages and sequencing, and [stream.py](stream.py) exposes connection state, samples, and coverage to the collector. Use the shared API transport and price-level helpers. The collector archives and publishes the output.

Keep Bybit's date bounds, sequence reset behavior, and liquidation position-side meaning in this adapter. Use [REST tests](../../../../tests/test_rest.py) and [stream tests](../../../../tests/test_websocket.py) when changing it. The adapter currently covers BTCUSDT only. Historical books and liquidation coverage rely on previously captured streams.

The batch history adapter lives under [history/sources/](../../../history/sources/bybit.py). Both adapters use the same [venue REST request functions](../../../venues/bybit.py). See the [historical workflow](../../../HISTORY.md#source-and-data-dictionary) for archive and REST routes.
