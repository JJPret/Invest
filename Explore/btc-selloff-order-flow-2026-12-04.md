# Bitcoin sell-off order flow, 3–4 December 2026

The **3 December** tape supports a two-stage sell-off. Aggressive selling was already visible on Bybit before the two largest reported waves of long liquidations, and displayed bids thinned in both the spot and perpetual books. At the **4 December** low, aggressive selling gave way to aggressive buying and a burst of short liquidations. Falling open interest accompanied both episodes, with different liquidation sides.

[Price and news timeline](btc-selloff-2026-12-04.md) · [Interactive timeline](../data/_runs/btc-selloff-2026-12-04/btc-order-flow-timeline.html) · [Aligned one-minute data](../data/_runs/btc-selloff-2026-12-04/aligned-minute-evidence.csv) · [Five-minute liquidation data](../data/_runs/btc-selloff-2026-12-04/liquidation-five-minute-evidence.csv)

## 3 December, 10:30–12:30 SAST

| SAST interval | Bybit spot trade delta | Bybit perpetual trade delta | Reported BTC long liquidations |
| --- | ---: | ---: | ---: |
| 10:30–10:55 | −3 BTC | −294 BTC | US$2.2m |
| 10:55–11:20 | −135 BTC | −1,311 BTC | US$12.6m |
| 11:35–11:40 | −40 BTC | −1,934 BTC | US$135.8m |
| 11:50–11:55 | +11 BTC | −1,744 BTC | US$101.6m |
| 12:00–12:30 | +64 BTC | +986 BTC | US$2.7m |

Trade delta is aggressive buy size minus aggressive sell size. The liquidation column is a cross-exchange replay sample. The 11:35 and 11:50 bursts are the largest within the study window. Across 10:55–12:00, Bybit recorded **5,968 BTC** of net aggressive perpetual selling and **87 BTC** of net aggressive spot selling. [Bybit trade archive](https://public.bybit.com/trading/BTCUSDT/) · [Reported liquidation replay](https://chartevidence.com/replay?m=btc&day=2026-12-03)

**Liquidity.** Median Bybit spot bid depth across the best 50 levels fell from **7.36 BTC** before the sharp leg to **6.70 BTC** during 10:55–12:00. In the 11:50–11:55 burst it was **5.90 BTC**, about **20% below** the pre-leg median. The quoted spread rose from **0.018** to **0.085 basis points** in that burst. Perpetual bid depth fell from **12.79 BTC** before the leg to **9.26 BTC** during it and **3.78 BTC** in the 11:50–11:55 burst, about **70% below** the pre-leg median. Perpetual ask depth was **20.65 BTC** in that burst, versus **22.55 BTC** before the leg. These are displayed book measurements. They combine the effects of executions, order additions, and cancellations.

**Positioning.** Open interest fell **2.1% on Bybit** and **5.1% on OKX** between 10:55 and 12:00. OKX’s largest sampled drop within the leg was around 11:30–11:35, while Bybit’s was around 11:50–11:55. From 10:55 to 11:20, the signed trade imbalance was **−16.4% of gross spot volume** and **−21.1% of gross perpetual volume** on Bybit. During the 11:50 burst, the spot tape had slightly more aggressive buying while the perpetual tape stayed strongly sell-heavy. The evidence puts aggressive selling ahead of the two largest liquidation waves and shows thinner bids and leveraged unwinding during the sell-off. Five-minute open-interest samples leave the precise ordering within each interval unresolved.

## 4 December, 09:30–11:30 SAST

The BTC replay’s largest reported long-liquidation burst in this window was **US$23.9m at 09:50–09:55**. BTC later traded down to **50,100 USDT** in the 10:30 candle. The table focuses on the turn around that low.

| SAST interval | OKX spot trade delta | OKX perpetual trade delta | BTC long liquidations in replay | BTC short liquidations in replay |
| --- | ---: | ---: | ---: | ---: |
| 10:20–10:26 | −65 BTC | −153 BTC | US$0.58m | US$0.13m |
| 10:26–10:31 | −46 BTC | −194 BTC | US$2.70m | US$0.01m |
| 10:31–10:35 | +77 BTC | +1,064 BTC | Zero in replay | US$3.08m |
| 10:35–10:40 | +32 BTC | −611 BTC | US$0.89m | US$0.44m |

OKX’s own perpetual liquidation endpoint also recorded approximately **2.46m USDT of short liquidations** in reported notional at bankruptcy prices in 10:31–10:35. BTC spot closed near **50,250 USDT** in the 10:30 candle and near **51,267 USDT** in the 10:35 candle on both exchanges. Over the 10:30–10:35 open-interest interval, Bybit fell **2.4%** and OKX fell **0.8%**. The rebound is consistent with aggressive buying and short positions being forced to close. [OKX market-data docs](https://www.okx.com/docs-v5/en/) · [Reported liquidation replay](https://chartevidence.com/replay?m=btc&day=2026-12-04)

Spot returns on Bybit and OKX were most closely aligned at zero one-minute lag in both study windows (correlations **0.9993** and **0.9985**, tested over offsets from −2 to +2 minutes). Minute data leave any faster venue lead unresolved.

## Coverage and interpretation

- **3 December.** The study uses **2,025,072 Bybit spot and perpetual trades** covering all 120 minutes in both markets. Trade volumes reconcile to the local BTC candles. The sequenced books yielded **720 valid 10-second samples per market**, using the best 50 levels on each side. Prices and five-minute open interest come from saved Bybit and OKX Parquet. [Bybit trade and book sources](../api/HISTORY.md#source-and-data-dictionary)
- **4 December.** The OKX trade comparison covers 10:20–10:40 with **48,463 spot** and **494,362 perpetual** trades. Trade-ID continuity and BTC candle volumes reconcile in both markets. Both Bybit book listings lacked a 4 December archive, and the linear archive URL returned HTTP 404. The OKX book catalog had no files for either event date when checked. The second day's liquidity-thinning hypothesis remains open. [OKX archives](https://www.okx.com/historical-data)
- **Liquidations.** The Chart Evidence replay included the largest **15,000 of 51,526** reported BTC events for 3 December and **9,296 events** through its 4 December retrieval cutoff. Its sums are for captured reports, with 3 December truncated by the replay cap. OKX REST is a separate, overlapping source. Its timestamp pagination can miss tied reports at page boundaries. The analysis uses reported events and excludes the replay's modeled liquidation levels. [Replay methodology](https://chartevidence.com/learn/replay)
