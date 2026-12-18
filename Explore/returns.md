# Returns

Measure how much BTC moved over a fixed interval.

## Calculation

Use the log of current close divided by previous close. Sum consecutive log returns for longer windows. Keep the app's existing arithmetic return as a separate field when reusing it.

## First output

Plot one- and five-minute returns per venue and market using closed candles. Leave a missing bar and returns that depend on it blank. [Stored candle fields](../api/HISTORY.md#source-and-data-dictionary)
