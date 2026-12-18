# Cross-venue lead–lag

Test whether BTC price moves tend to appear first at one venue.

## Calculation

Align one-minute spot returns between venues, then repeat for perpetuals. Compare return correlations at offsets from −5 to +5 minutes and define the sign of the lag in the output. [Makarov and Schoar](https://swlb1.aeaweb.org/articles?id=10.1257%2Fpandp.20191020)

## First output

Plot correlation by lag and check stability on later periods. Use shared coverage and check that clock alignment and stale prices cannot explain a detected lag.
