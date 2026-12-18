# Book imbalance

Measure which side of the displayed book has more resting size at an instant.

## Calculation

Divide bid depth minus ask depth by their sum. Start with the best bid and ask, then compare a fixed depth band. The result ranges from −1 to +1 when total depth is positive. [Gould and Bonart](https://arxiv.org/abs/1512.03492)

## First output

Plot imbalance alongside midpoint changes from valid saved snapshots. Keep the sampling interval explicit. Test any forecasting use on later data.
