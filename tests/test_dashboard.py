from datetime import date, datetime, timezone

from ui.charts import PANELS, figure


def test_dashboard_filters_utc_dates_and_preserves_gaps():
    first = datetime(2026, 11, 24, 23, 59, tzinfo=timezone.utc)
    second = datetime(2026, 11, 25, 0, 0, tzinfo=timezone.utc)
    third = datetime(2026, 11, 25, 0, 1, tzinfo=timezone.utc)
    metrics = {key: 1.0 for _, _, traces in PANELS for key, _ in traces}
    rows = [
        dict(metrics, timestamp_utc=first),
        dict(metrics, timestamp_utc=second, spot_spread_bps=None),
        dict(metrics, timestamp_utc=third),
    ]
    chart = figure(rows, date(2026, 11, 25), date(2026, 11, 25))
    assert len(chart.data) == sum(len(traces) for _, _, traces in PANELS)
    assert all(tuple(trace.x) == (second, third) for trace in chart.data)
    spread = next(trace for trace in chart.data if trace.name == "Bid–ask spread · Spot")
    assert tuple(spread.y) == (None, 1.0)
    assert spread.connectgaps is False
    assert {"Funding · Indicative", "Funding · Settled"}.issubset(trace.name for trace in chart.data)
    assert chart.layout.xaxis.matches == f"x{len(PANELS)}"
    assert "No market observations" in figure(rows, date(2026, 11, 26)).layout.annotations[0].text
