# Displayed depth

Measure how much size is resting close to the current price.

## Calculation

Sum bid and ask size separately within fixed bands around the midpoint, starting at 5 and 10 basis points. Keep BTC size and optionally convert each level to USDT using its price.

## First output

Plot bid and ask depth by band. Flag bands that reach past the retained levels, and use the saved top 50 levels for comparable samples. [Book schema](../api/README.md#normalized-observation-schema)
