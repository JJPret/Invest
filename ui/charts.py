"""Plotly chart definitions and rendering."""

from datetime import timedelta

import plotly.graph_objects as go
from plotly.subplots import make_subplots

PANELS = (
    ("BTC price", "USDT", (("spot_close", "Spot"), ("linear_close", "Perpetual"),
                          ("mark_price", "Mark"))),
    ("One-minute returns", "Decimal return", (("spot_return_1m", "Spot"), ("linear_return_1m", "Perpetual"))),
    ("Traded volume", "BTC", (("spot_volume_btc", "Spot"), ("linear_volume_btc", "Perpetual"))),
    ("Perpetual premium", "Decimal premium", (("premium", "Last / index − 1"),)),
    ("Open interest", "BTC", (("open_interest_btc", "Open interest"),)),
    ("Five-minute open interest change", "Decimal change", (("open_interest_change", "Change"),)),
    ("Funding", "Decimal rate", (("indicative_funding", "Indicative"), ("settled_funding", "Settled"))),
    ("Bid–ask spread", "bps", (("spot_spread_bps", "Spot"), ("linear_spread_bps", "Perpetual"))),
    ("Displayed depth", "BTC", (("spot_bid_depth_btc", "Spot bids"), ("spot_ask_depth_btc", "Spot asks"),
                               ("linear_bid_depth_btc", "Perpetual bids"), ("linear_ask_depth_btc", "Perpetual asks"))),
    ("Reported liquidations", "USDT", (("reported_notional_usdt", "Reported notional"),)),
    ("Reported liquidation intensity", "Share of turnover", (("liquidation_intensity", "Intensity"),)),
)
COLORS = ("#157d86", "#a54630", "#6655a6", "#3c658f")


def figure(rows, start=None, end=None):
    if rows and start is None and end is None:
        start = rows[-1]["timestamp_utc"].date() - timedelta(days=1)
    selected = [
        row for row in rows
        if (start is None or row["timestamp_utc"].date() >= start)
        and (end is None or row["timestamp_utc"].date() <= end)
    ]
    if not selected:
        empty = go.Figure()
        empty.add_annotation(text="No market observations in this UTC range.", showarrow=False)
        empty.update_xaxes(visible=False)
        empty.update_yaxes(visible=False)
        empty.update_layout(template="plotly_white", height=300)
        return empty

    chart = make_subplots(rows=len(PANELS), cols=1, shared_xaxes=True,
                          subplot_titles=[panel[0] for panel in PANELS], vertical_spacing=0.027)
    times = [row["timestamp_utc"] for row in selected]
    for index, (title, unit, traces) in enumerate(PANELS, start=1):
        for color, (key, label) in zip(COLORS, traces):
            chart.add_trace(go.Scattergl(
                x=times, y=[row[key] for row in selected], mode="lines", connectgaps=False,
                name=f"{title} · {label}", line={"color": color, "width": 1.6},
                hovertemplate="%{y:.6g} " + unit + "<extra>%{fullData.name}</extra>",
            ), row=index, col=1)
        chart.update_yaxes(title_text=unit, row=index, col=1)
    chart.update_xaxes(title_text="UTC", row=len(PANELS), col=1)
    chart.update_layout(template="plotly_white", height=2600, hovermode="x unified",
                        showlegend=True, legend={"orientation": "h"}, margin={"l": 90, "r": 28},
                        paper_bgcolor="#fff", font={"family": "Segoe UI, sans-serif", "color": "#19283b"},
                        uirevision=f"{start}/{end}")
    return chart


