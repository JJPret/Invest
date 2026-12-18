# Order flow imbalance

Measure how changes at the best bid and ask alter displayed supply and demand over time.

## Calculation

Use the Cont, Kukanov, and Stoikov best-quote method. At unchanged prices, use the change in bid size minus the change in ask size. At changed prices, use the old or new best-queue size according to the study's quote-transition rules. Sum contributions over each time window. [The Price Impact of Order Book Events](https://arxiv.org/abs/1011.6402)

## First output

Compute one-minute OFI on a short stretch of replayable incremental book updates. Reset at snapshots. Exclude windows with missed or unverified sequences from verified results. Ordinary minute snapshots lack the intervening updates required for this calculation. [Public book feeds](EXPLAIN_ME.md#where-to-get-it)
