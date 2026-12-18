# Book sweep slippage

Estimate the price of filling a simulated order against displayed liquidity.

## Calculation

For a buy, consume asks from cheapest upward. For a sell, consume bids from highest downward. Compute the size-weighted fill price and its adverse distance from the starting midpoint in basis points.

## First output

Report buy and sell costs for 0.1, 1, and 5 BTC, and flag insufficient visible depth. Treat results as static estimates before fees, latency, and changes to the book. [Book schema](../api/README.md#normalized-observation-schema)
