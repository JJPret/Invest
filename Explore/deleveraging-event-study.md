# Deleveraging event study

Test what happens to BTC prices after a sharp drop in open interest with reported liquidation activity and thinner displayed depth.

## Calculation

Define an event using only observations available at detection time. Set thresholds on an earlier sample. On later data, compare four-hour and 24-hour returns with similar covered windows and handle overlapping events. [MacKinlay's event-study framework](https://www.bu.edu/econ/files/2011/01/MacKinlay-1996-Event-Studies-in-Economics-and-Finance.pdf)

## First output

Report event counts, median returns, and uncertainty by venue. Check overlap among book, liquidation, and open-interest feeds before choosing dates. [Existing investigation](../investigate/forced_deleveraging/README.md)
