# Reported liquidation intensity

Measure whether exchange-reported forced closures cluster during active trading.

## Calculation

Sum reported liquidation notional over five-minute windows and divide by same-venue perpetual USDT turnover. Keep counts and notionals by liquidated position side where established. Bybit supplies position side. OKX's normalized field represents order side, with native position side retained in the payload. [Bybit contract](../api/live/sources/bybit/README.md) · [OKX contract](../api/live/sources/okx/README.md)

## First output

Plot intensity, counts, and observed subscription coverage. Use covered windows and mark gaps as unknown. Interpret results as reported intensity under each venue's feed limits.
