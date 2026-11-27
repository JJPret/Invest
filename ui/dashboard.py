"""Serve the dashboard and request market data from the indicator API."""

import argparse
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from plotly.offline import get_plotlyjs

from api.indicators import VENUE, VENUES, DataUnavailable, dashboard_indicators

from .charts import figure
from .components import PAGE


def handler(root, venue=VENUE):
    class DashboardHandler(BaseHTTPRequestHandler):
        def send(self, status, content_type, body):
            payload = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            request = urlsplit(self.path)
            if request.path == "/":
                self.send(200, "text/html", PAGE.replace("__VENUE__", venue.upper()))
            elif request.path == "/plotly.js":
                self.send(200, "text/javascript", get_plotlyjs())
            elif request.path == "/figure":
                parameters = parse_qs(request.query)
                try:
                    start, end = [
                        date.fromisoformat(parameters[key][0]) if key in parameters else None
                        for key in ("start", "end")
                    ]
                    if start and end and start > end:
                        raise ValueError
                except ValueError:
                    self.send(400, "text/plain", "Select a valid UTC date range.")
                    return
                try:
                    rows = dashboard_indicators(root, start, end, venue=venue)
                    payload = figure(rows, start, end).to_json()
                except DataUnavailable as error:
                    self.log_error("%s", error)
                    self.send(503, "text/plain", "Market data temporarily unavailable.")
                    return
                self.send(200, "application/json", payload)
            else:
                self.send(404, "text/plain", "Page not found.")

    return DashboardHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--port", type=int, default=8050)
    parser.add_argument("--venue", choices=VENUES, default=VENUE)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler(args.data_dir, args.venue)) as server:
        print(f"Dashboard at http://127.0.0.1:{args.port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
