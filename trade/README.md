# Trading boundary

This directory is reserved for future trading functionality. It currently contains this guide. The [MVP](../MVP_PLAN.md) covers market data and inspection. Any future trading workflow requires an explicit change in scope.

Trading-specific decisions would belong here. Reuse the [API](../api/README.md) for market-data inputs and keep venue communication in the API integration layer. Keep any future configuration outside source files where it contains credentials. Define and test execution behavior independently with deterministic fixtures before adding an operational entry point.
