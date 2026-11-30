# Application tests

Tests validate published contracts, collection and indicator behavior, storage compatibility, and presentation. They use temporary roots, mocked transports or a loopback dashboard, and deterministic clocks where timing matters. Keep implementation code in its owning application package.

| Area | Files |
| --- | --- |
| Layering and CLI arguments | [test_architecture.py](test_architecture.py), [test_setup.py](test_setup.py) |
| REST, WebSocket, and venue-specific behavior | [test_rest.py](test_rest.py), [test_websocket.py](test_websocket.py), [test_okx.py](test_okx.py) |
| Validation and persistence | [test_output_contracts.py](test_output_contracts.py), [test_storage.py](test_storage.py) |
| Indicators, dashboard, and pipeline | [test_indicators.py](test_indicators.py), [test_dashboard.py](test_dashboard.py), [test_pipeline.py](test_pipeline.py) |

Run `.venv/Scripts/python -m pytest` from the repository root. [pytest.ini](../pytest.ini) scopes discovery to this directory. Start with the affected file, then run the full suite. Use real application entry points for integration checks. Prefer focused fixtures over mocks that duplicate implementation details. Cover stable keys, UTC boundaries, and incomplete observations when changing the relevant paths.

The automated suite covers reconnect and liquidation parsing with fixtures. A bounded live check adds evidence about venue availability and subscription behavior. Keep those checks out of the default suite and use a separate [data root](../data/README.md).

Test the historical workflow with `python -m pytest tests/test_history.py`. The suite uses mocked public REST responses, ZIP and tar fixtures, and temporary Parquet roots. See the [history guide](../api/HISTORY.md) for separate live checks.
