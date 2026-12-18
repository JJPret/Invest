# Trade volume delta

Measure how much more BTC traded on the aggressive buy side than on the aggressive sell side.

## Calculation

Sum taker-buy sizes and subtract taker-sell sizes in each minute. Also compute delta divided by gross traded size when volume is positive. [Signed volume in crypto markets](https://eprints.lse.ac.uk/118909/1/DP782.pdf)

## First output

Show buy BTC, sell BTC, and delta for one pilot day. Deduplicate by venue, instrument, and trade ID, and reconcile gross volume against covered candles. Use [trade feeds and archives](EXPLAIN_ME.md#where-to-get-it).
