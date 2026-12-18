# Volume-weighted average price

Summarize the average execution price over a window, weighted by traded size.

## Calculation

Divide total USDT turnover by total BTC volume. With matched, complete candle totals this gives the aggregate VWAP across those candles. With individual trades, sum price times size and divide by total size. [Busseti and Boyd](https://web.stanford.edu/~boyd/papers/vwap_opt_exec.html)

## First output

Plot UTC-day VWAP and the close's distance from VWAP in basis points per venue and market. Leave zero-volume or incomplete windows blank.
