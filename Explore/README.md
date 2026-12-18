# Bitcoin quantitative research plan

Explore covers Bybit and OKX BTC/USDT spot and USDT-margined perpetuals. Each method file specifies the calculation, inputs, and first output.

| Order | Methods | Starting data |
| --- | --- | --- |
| 1. Price and derivatives | [Returns](returns.md), [realized volatility](realized-volatility.md), [VWAP](vwap.md), [volume surprise](volume-surprise.md), [perpetual basis](perpetual-basis.md), [settled funding](settled-funding.md), [open interest change](open-interest-change.md) | Stored candles, funding, and open interest. Check the OKX gaps. |
| 2. Displayed liquidity | [Spread](bid-ask-spread.md), [depth](displayed-depth.md), [book imbalance](book-imbalance.md), [book sweep slippage](book-sweep-slippage.md) | Valid saved book snapshots. Start with Bybit spot and label the sampled dates. |
| 3. Order flow | [Trade volume delta](trade-volume-delta.md), [cumulative volume delta](cumulative-volume-delta.md), [order flow imbalance](order-flow-imbalance.md), [price impact](price-impact.md) | Read [Explain me](EXPLAIN_ME.md). Start with a trade archive pilot day or a short live session. Event-level OFI needs book updates. |
| 4. Combined studies | [Reported liquidation intensity](reported-liquidation-intensity.md), [cross-venue lead–lag](cross-venue-lead-lag.md), [deleveraging event study](deleveraging-event-study.md) | Use overlapping coverage and keep venue and market labels. |

Use the [coverage report](../data/_history/DATA_COVERAGE.md) to choose dates. Keep UTC exchange and receipt times, flag missing intervals, and exclude gaps from comparisons. For point-in-time tests, use information available by the decision time. Reuse the [existing indicator calculations](../api/README.md#collection-and-indicators) and follow the [research workflow](../investigate/README.md) when implementing.

## Sell-off case study

[Bitcoin sell-off, 1–4 December 2026](btc-selloff-2026-12-04.md) applies the methods to the recent drop. It aligns Bybit and OKX candles, turnover, open interest, funding, and basis with the news timeline and reported liquidations.

[Execution results](btc-selloff-order-flow-2026-12-04.md) tests the order-flow hypotheses against downloaded trades, Bybit books, and reported liquidation timestamps.

For future sell-offs, date the sharpest drop, compare trading activity and positioning across venues, then test competing explanations against timestamped news, signed trades, book depth, and liquidation reports. Record which evidence covers the event and which hypotheses remain open.
