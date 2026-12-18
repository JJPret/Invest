# Realized volatility

Measure how much BTC moved during an interval, regardless of direction.

## Calculation

Sum squared log returns and take the square root. Start with five-minute returns over UTC days. Compare with one-minute sampling as a sensitivity check. [Andersen, Bollerslev, Diebold, and Labys](https://users.ssc.wisc.edu/~behansen/718/Anderson2003.pdf)

## First output

Plot daily realized volatility and the fraction of expected bars present. Start with fully covered days.
