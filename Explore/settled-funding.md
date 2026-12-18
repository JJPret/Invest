# Settled funding

Measure the periodic cash transfers associated with holding a perpetual position.

## Calculation

Use recorded settlement timestamps and signed rates. For a fixed USDT notional, multiply each rate by that notional and reverse the sign for a long position. Verify venue sign conventions. Compare sums over the same UTC window using actual settlements. [Perpetual Futures Pricing](https://arxiv.org/abs/2310.11771)

## First output

Plot realized rates and cumulative funding for a fixed long or short notional. Show gaps and treat indicative quotes as their own series. [Repository funding sources](../api/HISTORY.md#source-and-data-dictionary)
