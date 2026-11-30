"""OKX historical REST and archive catalog mapping."""

import re
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import PureWindowsPath

from ...venues import okx as rest

ARCHIVE_PATH = "/api/v5/public/market-data-history"
ARCHIVE_BASE = "https://www.okx.com"
PATHS = {
    "candles": "/api/v5/market/history-candles",
    "mark_candles": "/api/v5/market/history-mark-price-candles",
    "index_candles": "/api/v5/market/history-index-candles",
    "open_interest": "/api/v5/rubik/stat/contracts/open-interest-history",
    "funding": "/api/v5/public/funding-rate-history",
}
UTC8 = timezone(timedelta(hours=8))


def pages(client, series, lower, upper, capture, *, probe=False):
    dataset = series.dataset
    instrument = "BTC-USDT" if dataset == "index_candles" else series.instrument
    params = {"instId": instrument}
    cursor = "after"
    limit = 100
    if dataset == "open_interest":
        params["period"] = "5m"
        cursor = "end"
    elif dataset != "funding":
        limit = 300 if dataset == "candles" else 100
        params["bar"] = "1m"
    if probe:
        limit = 2
    while lower < upper:
        feed = (dataset, series.market, PATHS[dataset], {**params, "limit": limit, cursor: str(upper)})
        payload, received, ref = rest.fetch(client, feed, capture)
        rows = payload["data"]
        if not rows:
            break
        stamps = [int(row["fundingTime"] if dataset == "funding" else row[0]) for row in rows]
        oldest = min(stamps)
        if oldest >= upper:
            raise ValueError("Nonadvancing OKX history page")
        yield [(stamp, values(series, row)) for stamp, row in zip(stamps, rows)
               if lower <= stamp < upper and
               (dataset in ("funding", "open_interest") or row[-1] == "1")], received, ref
        if probe:
            break
        upper = oldest
        time.sleep(0.12)


def values(series, row):
    dataset = series.dataset
    if dataset == "open_interest":
        return {"open_interest_btc": row[2]}
    if dataset == "funding":
        if row["instId"] != series.instrument:
            raise ValueError("Unexpected OKX funding instrument")
        return {"settled_funding": row["realizedRate"]}
    values = dict(zip(("open", "high", "low", "close"), row[1:5], strict=True))
    if dataset == "candles":
        values.update(volume_btc=row[5] if series.market == "spot" else row[6], turnover_usdt=row[7])
    return values


def catalog_params(series, module, start, end):
    clock = timezone.utc if module in ("4", "6") else UTC8
    params = {
        "module": module,
        "dateAggrType": "monthly" if module == "3" else "daily",
        "instType": "SPOT" if series.market == "spot" else "SWAP",
        "begin": int(datetime.combine(start, datetime.min.time(), clock).timestamp() * 1000),
        "end": int(datetime.combine(end, datetime.min.time(), clock).timestamp() * 1000),
    }
    key = "instIdList" if series.market == "spot" else "instFamilyList"
    params[key] = "BTC-USDT"
    return params


def catalog(client, series, module, start, end):
    feed = (series.dataset, series.market, ARCHIVE_BASE + ARCHIVE_PATH, catalog_params(series, module, start, end))
    payload, _, _ = rest.fetch(client, feed, lambda body, _: body.get("msg", ""))
    for result in payload["data"]:
        for group in result["details"]:
            for item in group["groupDetails"]:
                name = item["filename"]
                if PureWindowsPath(name).name != name:
                    raise ValueError(f"Invalid OKX archive filename {name!r}")
                prefix = series.instrument + "-"
                if not name.startswith(prefix) or (series.market == "spot" and name.startswith("BTC-USDT-SWAP-")):
                    continue
                part = re.search(r"(\d{4}-\d{2}(?:-\d{2})?)\.(?:zip|tar\.gz)$", name)
                if not part:
                    continue
                key = part[1]
                day = date.fromisoformat(key if len(key) == 10 else key + "-01")
                size = float(item["sizeMB"])
                yield day, len(key) == 7, name, item["url"], int(size * 1024**2) if size > 0 else None


def book_message(row, series):
    if row["instId"] != series.instrument or row["action"] not in ("snapshot", "update"):
        raise ValueError("Unexpected OKX archive book instrument or action")
    return (int(row["ts"]), row["action"] == "snapshot", row["bids"], row["asks"],
            int(row["seqId"]) if "seqId" in row else None, int(row["seqId"]) if "seqId" in row else None,
            int(row["prevSeqId"]) if "prevSeqId" in row else None)

