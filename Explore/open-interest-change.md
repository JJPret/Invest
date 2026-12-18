# Open interest change

Measure whether the outstanding perpetual position size grew or shrank.

## Calculation

Subtract the previous five-minute observation in BTC and divide by that previous value for percentage change. Pair changes with returns to compare positioning and price behavior. Each contract has both a long and a short.

## First output

Plot BTC and percent changes per venue using consecutive observations. Use the longer Bybit history first. Keep gaps and the shorter OKX history window visible. [Repository open-interest sources](../api/HISTORY.md#source-and-data-dictionary)
