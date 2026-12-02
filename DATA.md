BTC/USDT market data collected from Bybit and OKX: 

Spot
- Prices (1-minute OHLC and last-price quotes, with spot quotes on OKX only)
- Volume (BTC) and turnover (USDT)
- Order books (bid and ask prices and sizes, up to 50 levels per side)


Perpetual
- Prices (1-minute OHLC and last-price quotes, with spot quotes on OKX only)
- Volume (BTC) and turnover (USDT)
- Order books (bid and ask prices and sizes, up to 50 levels per side)

- Perpetual mark price and BTC index price
- Perpetual open interest
- Perpetual funding rates (indicative and settled)


Additional
- Exchange-reported perpetual liquidations (side, size, and reported price)


Calculated by the app: 
- Spot and perpetual bid–ask spread
- Displayed depth
- 1-minute returns
- Perpetual premium
- 5-minute open-interest change
- Reported liquidation count, notional, and intensity.

## Historical data gaps

Public backfill starts on 1 January 2024 UTC, subject to these source limits.

- **Indicative funding and reported liquidations (Bybit and OKX).** We found no verified public history for these feeds. The app has them for periods covered by live collection. Settled funding is available historically.
- **Last-price ticker snapshots (Bybit and OKX).** We found no verified public history for these snapshots. One-minute candle closes are available.
- **Five-minute open interest.** OKX returned roughly the latest five days when tested. Bybit offers five-minute history back to January 2024.
- **Order-book spread and depth.** Bybit spot archive coverage starts on 29 April 2025. Bybit perpetual and both OKX markets have archive files from January 2024. Spread and depth can be calculated for usable samples. The tested OKX files lack sequence IDs, so we can check date and minute coverage but cannot verify that every update within each file was captured.

See the [historical backfill guide](api/HISTORY.md) for source details and validation results.
