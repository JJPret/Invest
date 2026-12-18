# Bitcoin sell-off, 1–4 December 2026

Bitcoin fell **18.5% from its 1 December high to its 4 December low** on both Bybit and OKX spot. The strongest identifiable catalyst was the public warning about AI advances and cryptographic security. Heavy perpetual trading, a drop in open interest during the sharpest leg, and external liquidation reports suggest forced selling amplified the move. Open interest still ended 3 December higher on both venues, so the brief unwind occurred within a day of net position growth.

## What happened

Prices are **BTC/USDT spot**. Times are **SAST** and intraminute highs and lows are assigned to their one-minute candle. The cutoff is **4 December at 12:44 SAST**.

| Time | Bybit | OKX | Observation |
| --- | ---: | ---: | --- |
| 1 Dec, 13:05–13:06 | 61,509 | 61,500 | High of the study window |
| 2 Dec, 21:55 | 59,816 | 59,819 | Near the time of the first report used here on the U.S. warning. [The Block, 2 December](https://www.theblock.co/news/ecosystems/2026-12-02-nsa-urges-faster-post-quantum-shift-as-crypto-weighs-anthropics-lattice-research-449534) |
| 3 Dec, 10:54–11:54 | 56,138 → 52,561 | 56,140 → 52,554 | Sharpest rolling hour in the window, down **6.37%** and **6.39%** |
| 3 Dec, 14:55–14:56 | 50,848 | 50,847 | Intraday low. The UTC day closed down **10.3%** on both venues. |
| 4 Dec, 10:30–10:31 | 50,100 | 50,100 | New low, down **18.5%** from 1 December |
| 4 Dec, 12:44 | 51,575 | 51,573 | Partial rebound by the cutoff |

### What the trading data adds

| Measure | Bybit | OKX |
| --- | ---: | ---: |
| Spot turnover in the sharpest hour | 217m USDT, **5.7×** baseline | 337m USDT, **28.9×** baseline |
| Perpetual turnover in the same hour | 2.09bn USDT, **10.7×** baseline | 3.43bn USDT, **17.2×** baseline |
| Perpetual open interest, 10:55–12:00 on 3 Dec | **−2.1%** | **−5.1%** |
| Perpetual open interest, full 3 Dec UTC day | **+4.4%** | **+9.7%** |
| Perpetual discount to spot, start to end of the hour | 4.6 → 7.1 bps | 6.0 → 7.5 bps |

The turnover baseline is the median for the same 60-minute interval on the preceding seven days. Daily spot realized volatility from one-minute returns rose on both venues from about **2.4% to 8.6%** between 2 and 3 December UTC. At the 10:00 SAST funding settlement on 3 December, Bybit was slightly negative (**−0.0052%**) and OKX was near zero (**+0.0009%**). The discount widened on both venues, while settled funding showed a mixed picture.

## Why it may have fallen so far

1. **Likely catalyst — traders repriced cryptographic security risk.** The 2 December U.S. interagency statement warned that AI discoveries had implications for some current cryptography and urged faster preparation. Its assessment was that the advances posed no immediate, widespread threat. The warning was in circulation before the sharpest hour, and Reuters reported that Ether also fell as investors reacted. This supports a crypto-wide response to the news. The precise share of BTC's decline attributable to it is unknown. [U.S. joint statement](https://www.whitehouse.gov/wp-content/uploads/2026/12/Encryption-Statement.pdf) · [Reuters](https://www.aol.com/articles/crypto-prices-sink-us-tech-073634000.html)
2. **Likely amplifier — forced closing of leveraged longs.** The local open-interest drop and wider perpetual discount coincided with the fastest sell-off. A CoinGlass snapshot reported by The Block around **14:21 SAST** put trailing 24-hour BTC liquidations at about **US$1.3bn**, within roughly **US$2bn** of crypto-wide liquidations dominated by longs. These are external estimates. Open interest counts outstanding contracts, so its later net increase allows for new positions opening alongside forced closures. [The Block, citing CoinGlass](https://www.theblock.co/news/markets/2026-12-03-bitcoin-plunges-15-amid-renewed-cryptography-warnings-as-liquidations-top-2-billion-449627)
3. **Possible additional pressure — ETF redemptions and thin liquidity.** Farside recorded **US$190.2m of net inflows on 2 December** and **US$715.6m of net outflows on 3 December**. Daily totals cannot date the selling to the sharpest hour. A thinner book could have made each wave of selling move prices further, but the local data lacks book updates and snapshots for the event. [Farside daily flows](https://farside.co.uk/bitcoin-etf-flow-all-data/)

## Order-flow follow-up

The [execution report](btc-selloff-order-flow-2026-12-04.md) tests the sequence against downloaded trade and book data and timestamped liquidation reports. The two event windows showed different liquidation timing around the price lows.

### Test design

For 3 December, **10:30–12:30 SAST**, retrieve overlapping trades, book updates, and timestamped liquidation reports. Compare [signed trade volume](trade-volume-delta.md), [spread](bid-ask-spread.md), and [depth](displayed-depth.md) before and during the open-interest drop. Aggressive selling ahead of the open-interest drop would support a two-stage sell-off. Liquidations arriving as bid depth thins would support the amplification hypothesis. Repeat around the 4 December low to test whether the same sequence recurred.

The local calculations use the main data root on **D:**, with **4,964 consecutive one-minute candles per spot and perpetual series** from 1 December 00:00 UTC through the cutoff. The case window has usable candles, open interest, and settled funding. The main data root lacked trade prints, order books, and liquidation coverage for these dates at the time of the initial study. The follow-up used a separate research folder for the case-specific downloads. [Local data layout](../data/README.md)
