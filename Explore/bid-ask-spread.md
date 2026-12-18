# Bid–ask spread

Measure the gap between the best displayed buy and sell prices.

## Calculation

Subtract the highest bid from the lowest ask. Divide by their midpoint and multiply by 10,000 for basis points.

## First output

Plot median and 95th-percentile quoted spread by venue and market. Reuse the existing calculation with valid sampled books and report sample coverage. [Existing indicators](../api/README.md#collection-and-indicators)
