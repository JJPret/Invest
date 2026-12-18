# Cumulative volume delta

Track whether aggressive buy or sell volume has accumulated over a session.

## Calculation

Take a running sum of [trade volume delta](trade-volume-delta.md) per venue and market, starting at zero at UTC midnight. Break the plot at coverage gaps and label any restart.

## First output

Plot the running total alongside price for one continuously covered day. Show the starting time and units because the cumulative level depends on both.
