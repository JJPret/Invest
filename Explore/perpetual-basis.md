# Perpetual basis

Measure how far perpetual prices sit above or below spot.

## Calculation

Align closed candles and calculate perpetual close divided by spot close minus one. Convert to basis points. Keep the existing perpetual-to-index premium as a separate reference series. [Ackerer, Hugonnier, and Jermann](https://arxiv.org/abs/2310.11771)

## First output

Plot the spot-relative basis and the index-relative premium per venue. Use matching price timestamps and leave unmatched bars blank.
