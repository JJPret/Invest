# OKX data contract

The collector uses public V5 feeds. `BTC-USDT` is spot, and `BTC-USDT-SWAP` is the USDT perpetual. Both become `BTCUSDT` in storage, with market types `spot` and `linear` respectively. The default root for this venue is `data/okx/`. See the [shared file and Parquet schemas](../../../README.md).

## REST requests and response mapping

Send an unauthenticated `GET` to `https://openapi.okx.com` with the parameters below. A successful response has `code: "0"` and a `data` array. Candle data uses positional arrays. The other endpoints return arrays of objects. The table lists the fields the collector reads. Native numeric values and timestamps are usually strings.

| Dataset and market | Path and query parameters | Polling | Native response to normalized columns |
| --- | --- | --- | --- |
| `candles`, both markets | `/api/v5/market/candles` with `instId=BTC-USDT` or `BTC-USDT-SWAP`, `bar=1m`, `limit=200` | 60 seconds | Each row contains `[ts, o, h, l, c, vol, volCcy, volCcyQuote, confirm]`. `ts` is the candle open in Unix milliseconds. `o`, `h`, `l`, and `c` become `open`, `high`, `low`, and `close`. `volume_btc` comes from `vol` for spot and `volCcy` for the swap. `volCcyQuote` becomes `turnover_usdt`. Only `confirm="1"` is published. |
| `ticker`, both markets | `/api/v5/market/ticker` with `instId=BTC-USDT` or `BTC-USDT-SWAP` | 60 seconds | `last` becomes `last_price` and `ts` is the exchange clock. |
| `mark_price`, `linear` | `/api/v5/public/mark-price` with `instType=SWAP&instId=BTC-USDT-SWAP` | 60 seconds | `markPx` becomes `mark_price` and `ts` is the exchange clock. |
| `index_price`, `linear` | `/api/v5/market/index-tickers` with `instId=BTC-USDT` | 60 seconds | `idxPx` becomes `index_price` and `ts` is the exchange clock. The underlying index ID is `BTC-USDT`. The resulting row is stored with the perpetual's other inputs. |
| `open_interest`, `linear` | `/api/v5/public/open-interest` with `instType=SWAP&instId=BTC-USDT-SWAP` | 300 seconds | `oiCcy` becomes `open_interest_btc` and `ts` is the exchange clock. The collector polls current snapshots for this instrument. |
| `indicative_funding`, `linear` | `/api/v5/public/funding-rate` with `instId=BTC-USDT-SWAP` | 60 seconds | `fundingRate` becomes `indicative_funding` and `ts` is the quote's exchange clock. |
| `funding`, `linear` | `/api/v5/public/funding-rate-history` with `instId=BTC-USDT-SWAP&limit=100` | 60 seconds | `realizedRate` becomes `settled_funding`. `fundingTime` is the settlement time. The response's predicted `fundingRate` remains in raw data. |
| `instrument`, `linear` metadata | `/api/v5/public/instruments` with `instType=SWAP&instId=BTC-USDT-SWAP` | On each perpetual stream connection | Expects one object for this instrument with `ctType="linear"`, `ctValCcy="BTC"`, and `settleCcy="USDT"`. The collector multiplies `ctVal` by `ctMult` (or 1 if the multiplier is empty) for the BTC value of one contract. This response is saved under `raw/linear-BTCUSDT/instrument/` and used for WebSocket conversion. |

The collector verifies `instId` in each object it normalizes. REST observations use the exchange timestamp in milliseconds rendered as a string for `record_id`. The [official OKX V5 guide](https://www.okx.com/docs-v5/en/) documents additional native response fields.

**Backfill inputs.** The collector accepts past UTC start and end times and keeps records in `[start, end)`. Candle backfill uses `/api/v5/market/history-candles` with the same candle parameters. Funding uses the funding history endpoint. The `after` parameter supplies an exclusive upper cursor in Unix milliseconds and moves to the oldest returned timestamp for the next page.

Illustrative response to `GET /api/v5/market/candles?instId=BTC-USDT-SWAP&bar=1m&limit=200`:

```json
{
  "code": "0",
  "msg": "",
  "data": [["1795773600000", "61000", "61050", "60990", "61020", "200", "2", "122040", "1"]]
}
```

## WebSocket requests and response mapping

The collector opens two connections to `wss://ws.okx.com/ws/v5/public`.

| Connection | Subscription message |
| --- | --- |
| Spot | `{"op":"subscribe","args":[{"channel":"books","instId":"BTC-USDT"}]}` |
| Perpetual | `{"op":"subscribe","args":[{"channel":"books","instId":"BTC-USDT-SWAP"},{"channel":"liquidation-orders","instType":"SWAP"}]}` |

| Channel or event | Native response fields used | Processed output |
| --- | --- | --- |
| `books` | `arg.channel`, `arg.instId`, and `action` (`snapshot` or `update`). Each element of `data` supplies `ts`, `seqId`, `prevSeqId` for updates, `bids`, and `asks`. The first two elements of each price level are price and size. Zero size deletes a level. | `orderbook` in both markets. `ts` is exchange time and `seqId` fills both `update_id` and `sequence`. Spot sizes are in BTC. The adapter converts swap sizes from contracts to BTC and samples the reconstructed top 50 levels per side every 20 seconds by default. |
| `liquidation-orders` | `arg.channel` and a `data` array of instruments with `instId` and `details`. Each detail uses `ts`, `side` (`buy` or `sell` order side), `sz` (contracts), and `bkPx` (the price reported by the liquidation feed). Additional fields such as `posSide` remain in the raw payload. | `liquidations` in `linear`. The collector keeps `BTC-USDT-SWAP` only, maps order side to `Buy` or `Sell`, converts `sz` to `size_btc`, and stores `bkPx` in the common `bankruptcy_price` column. The record ID hashes the native detail and adds the occurrence index for identical details within the message. The exchange exposes a limited feed. |
| Liquidation subscription acknowledgment | `event="subscribe"` with `arg.channel="liquidation-orders"` on the perpetual connection. | The collector starts `liquidation_coverage` at acknowledgment receipt and publishes sampled intervals. This dataset is generated locally. |

Illustrative native liquidation message:

```json
{
  "arg": {"channel": "liquidation-orders", "instType": "SWAP"},
  "data": [{
    "instId": "BTC-USDT-SWAP",
    "details": [{"ts": "1795773660010", "side": "sell", "posSide": "long", "sz": "12", "bkPx": "61019"}]
  }]
}
```

The perpetual raw stream archive under `raw/linear-BTCUSDT/orderbook/` can contain liquidation messages for other OKX swaps because the subscription is keyed by `instType`. See the Liquidation orders channel section of the [OKX V5 guide](https://www.okx.com/docs-v5/en/) for the native side, price, and quantity definitions.

The [Pydantic output models](schema.py) cover every processed dataset above. `OkxLiquidation` documents the order-side meaning of `side`, the contract conversion, and the source of the reported price. Instrument metadata is an auxiliary raw response. Use `OUTPUT_MODELS[dataset].model_json_schema()` to inspect the fields.

## Adapter development

[rest.py](rest.py) configures feeds, pagination, and the instrument metadata lookup. [schema.py](schema.py) defines processed datasets and maps native REST fields. [stream.py](stream.py) handles subscriptions, sequence links, contract conversion, and event normalization. Use shared transport and book helpers and return results through the collector's archive and publication path.

When changing a feed, cover its timestamp and native units in [OKX tests](../../../../tests/test_okx.py). Add fixtures for contract conversion and sequence resets when changing the stream. The adapter currently covers BTC-USDT and BTC-USDT-SWAP. Open interest uses live snapshots, and liquidation reporting is limited by the exchange feed.

The batch history adapter lives under [history/sources/](../../../history/sources/okx.py). Both adapters use the same [venue REST request functions](../../../venues/okx.py). See the [historical workflow](../../../HISTORY.md#source-and-data-dictionary) for archive and REST routes.
