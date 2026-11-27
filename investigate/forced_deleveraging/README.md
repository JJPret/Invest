# Forced deleveraging investigation

This directory reserves a future study of whether falling open interest, reported liquidations, and thinning liquidity are associated with price continuation or reversal over four-hour and 24-hour horizons. Read the [research guide](../README.md) and [MVP scope](../../MVP_PLAN.md) before adding analysis.

A future study should reuse [indicator API](../../api/README.md#collection-and-indicators) and store generated output under an isolated data root. Keep event definitions, horizon logic, and output interpretation local to this investigation. Record the venue, UTC sample window, observation cutoffs, and data exclusions. Use fixtures to check time alignment, the handling of missing data, and selection around coverage gaps.

This directory currently contains this study description. Reported liquidations are venue-specific observations and can be incomplete. The appropriate thresholds, sample period, and statistical method remain open research choices.
