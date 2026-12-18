# Volume surprise

Identify intervals when trading was unusually active for that time of day.

## Calculation

Divide 15-minute USDT turnover by its trailing median for the same UTC time slot, using only preceding days. Start with 28 days and report the number of valid baseline intervals.

## First output

Plot the ratio and absolute turnover by venue and market. Treat zero and missing turnover separately. [Stored turnover fields](../DATA.md)
