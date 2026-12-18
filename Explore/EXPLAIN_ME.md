# Order flow explained

A trade has a buyer and a seller. The **aggressor** is the side that accepts the price already offered by someone else. An aggressive buyer trades against the ask. An aggressive seller trades against the bid.

| What you see | What it measures |
| --- | --- |
| A candle | Open, high, low, close, and total volume in a window. The stored candles sum both aggressor sides together. |
| A trade feed | Executions with a time, price, size, and aggressor side. Use it for signed trade volume. |
| An order book | Resting bids and asks. A snapshot shows displayed size at one instant. Updates show how that size changes. |

## A minute of order flow

These are illustrative trades for one market. Start the running delta at zero.

| UTC time | Aggressor | Price (USDT) | Trade size | Signed BTC | Running delta |
| --- | --- | ---: | ---: | ---: | ---: |
| 10:00:02 | Buy | 100,010 | 0.8 BTC | +0.8 | +0.8 |
| 10:00:21 | Sell | 99,990 | 0.3 BTC | −0.3 | +0.5 |
| 10:00:48 | Buy | 100,010 | 0.5 BTC | +0.5 | +1.0 |

The candle records **1.6 BTC** of total volume. The trades reveal **+1.0 BTC** of [trade volume delta](trade-volume-delta.md), with 1.3 BTC bought aggressively and 0.3 BTC sold aggressively. The running column is [cumulative volume delta](cumulative-volume-delta.md).

If an ask at the same price shrinks by 0.5 BTC with no trade and the best bid stays fixed, trade delta stays at zero for that event. [Book order flow imbalance](order-flow-imbalance.md) increases by 0.5 BTC because displayed supply fell. The project's saved minute book snapshots support [book imbalance](book-imbalance.md). Event-level OFI requires the updates between snapshots.

## Where to get it

| Venue | Live trades | Recent trades | Live book and archives |
| --- | --- | --- | --- |
| Bybit | Subscribe to `publicTrade.BTCUSDT` on `/v5/public/spot` or `/v5/public/linear`. The `S` field gives the taker side. [Trade stream](https://bybit-exchange.github.io/docs/v5/websocket/public/trade) · [WebSocket endpoints](https://bybit-exchange.github.io/docs/v5/ws/connect) | `GET /v5/market/recent-trade` with `category` and `symbol`. [REST docs](https://bybit-exchange.github.io/docs/v5/market/recent-trade) | `orderbook.50.BTCUSDT` on the corresponding public socket. [Book stream](https://bybit-exchange.github.io/docs/v5/websocket/public/orderbook) · [Historical downloads](https://www.bybit.com/en/derivative-activity/history-data) |
| OKX | Subscribe to `trades-all` on `/ws/v5/business` for `BTC-USDT` or `BTC-USDT-SWAP`. Read `side` and `tradeId`. [Market-data docs](https://www.okx.com/docs-v5/en/) | `GET /api/v5/market/history-trades` with `instId`. OKX documents up to three months with pagination. [Market-data docs](https://www.okx.com/docs-v5/en/) | `books` on `/ws/v5/public` sends incremental depth after a snapshot. [Market-data docs](https://www.okx.com/docs-v5/en/) · [Historical downloads](https://www.okx.com/historical-data) |

These are public market-data feeds. The repository has a trade archive importer and separate perpetual-trade pilots for 1 January 2024. Start with one venue and a covered interval. Keep trade ID, event time, live receipt time, price, size, and side. Validate trade-side definitions and convert OKX swap contracts to BTC before comparing amounts. [Repository history guide](../api/HISTORY.md#order-books-and-optional-tick-trades)
