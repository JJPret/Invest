# Research investigations

Use this directory for independent research questions that build on normalized market observations and receipt-aware indicators. The [API](../api/README.md#collection-and-indicators) provides reusable calculations and collection orchestration. Provider requests, storage layout, and chart presentation belong to their respective layers.

The [forced deleveraging investigation](forced_deleveraging/README.md) records the first candidate question. The package currently provides a place for future investigations and has no executable study.

For a study, export receipt-aware data with `python -m api indicators --venue <venue>`. Read the per-venue files documented in [data](../data/README.md). Preserve venue, market, UTC event time, receipt time, and observed stream coverage. Document the sample window and use the same input snapshot when reproducing results. The retrospective dashboard is useful for inspection. Use receipt-aware values to construct historical signals.

Keep each hypothesis in a descriptive directory. Document its inputs, assumptions, exclusions, and reproducibility steps. Add deterministic tests for alignment and calculations before relying on a result. Exchange coverage and data availability limit the questions that can be answered.
