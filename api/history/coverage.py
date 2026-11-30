"""Gap planning and reports based on records actually present in Parquet."""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from ..schema import from_ms

DAY = timedelta(days=1)
UTC = timezone.utc


def midnight(day):
    return datetime.combine(day, datetime.min.time(), UTC)


def millis(timestamp):
    return int(timestamp.timestamp() * 1000)


def day_windows(start, end):
    day = start.date()
    while midnight(day) < end:
        yield day, max(start, midnight(day)), min(end, midnight(day + DAY))
        day += DAY


def missing_slots(start, end, stamps, seconds):
    step = seconds * 1000
    lower = (millis(start) + step - 1) // step * step
    upper = (millis(end) + step - 1) // step * step
    present = sorted(stamp for stamp in stamps if lower <= stamp < upper and stamp % step == 0)
    cursor = lower
    gaps = []
    for stamp in present:
        if cursor < stamp:
            gaps.append((cursor, stamp))
        cursor = stamp + step
    if cursor < upper:
        gaps.append((cursor, min(upper, millis(end))))
    return (upper - lower) // step, len(present), gaps


def intervals(values):
    result = []
    for start, end in sorted(values):
        if start >= end:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def uncovered(start, end, covered):
    result = []
    cursor = start
    for lower, upper in intervals(covered):
        if cursor < min(lower, end):
            result.append((cursor, min(lower, end)))
        cursor = max(cursor, upper)
    if cursor < end:
        result.append((cursor, end))
    return result


@dataclass
class Observed:
    count: int = 0
    duplicates: int = 0
    first: object = None
    last: object = None
    slots: dict = field(default_factory=dict)
    coverage: list = field(default_factory=list)

    def add(self, day, source, start, end, dataset):
        seen = set()
        values = self.slots.setdefault(day, set())
        for clock, exchange, identity in source:
            if dataset == "liquidation_coverage":
                self.coverage.append((millis(clock), millis(exchange)))
                continue
            if not start <= exchange < end:
                continue
            self.count += 1
            self.duplicates += identity in seen
            seen.add(identity)
            self.first = exchange if self.first is None else min(self.first, exchange)
            self.last = exchange if self.last is None else max(self.last, exchange)
            if dataset == "trades":
                continue
            stamp = millis(clock)
            if dataset in ("ticker", "indicative_funding", "orderbook"):
                # Historical book samples occur at the close of the minute they describe.
                if dataset == "orderbook" and identity.isdecimal():
                    stamp -= 1
                stamp = stamp // 60_000 * 60_000
            values.add(stamp)


def funding_gaps(start, end, stamps):
    """Flag gaps above eight hours without inferring a fixed schedule."""
    step = 8 * 3_600_000
    lo, hi = millis(start), millis(end)
    values = sorted(stamp for stamp in stamps if lo <= stamp < hi)
    if not values:
        return [(lo, hi)]
    leading = [(lo, values[0])] if values[0] - lo > step else []
    return leading + [(a + step, b) for a, b in zip(values, [*values[1:], hi]) if b - a > step]


def audit_row(series, start, end, records, attempts, catalog, cadence):
    dataset = series.dataset
    attempts = [item for item in attempts
                if datetime.fromisoformat(item["requested_start"]) < end
                and start < datetime.fromisoformat(item["requested_end"])]
    expected = matched = None
    slots = set().union(*records.slots.values())
    if series.seconds is not None:
        expected, matched, gaps = missing_slots(start, end, slots, series.seconds)
    elif dataset == "liquidations":
        gaps = uncovered(millis(start), millis(end), records.coverage)
    elif dataset == "funding":
        gaps = funding_gaps(start, end, slots)
    else:
        file_spans = [(millis(datetime.fromisoformat(item["requested_start"])),
                       millis(datetime.fromisoformat(item["requested_end"])))
                      for item in attempts if item.get("status") == "complete_verified"]
        gaps = uncovered(millis(start), millis(end), file_spans)
    statuses = {item["status"] for item in attempts}
    if series.model is None:
        status = "partial" if records.count or records.coverage else "unavailable" if dataset == "liquidations" else "unsupported"
    elif records.count:
        status = ("complete_verified" if not gaps and not records.duplicates and expected is not None
                  and not any(item.get("no_sequence") or item.get("sequence_or_time_gaps") or item.get("conflicts")
                              for item in attempts)
                  else "partial")
    elif "error" in statuses:
        status = "error"
    elif "unavailable" in statuses:
        status = "unavailable"
    elif "awaiting_publication" in statuses:
        status = "awaiting_publication"
    else:
        status = "unverified"
    return {
        "exchange": series.venue, "market": series.market, "instrument": series.instrument,
        "dataset": dataset, "status": status, "requested_start": start.isoformat(), "requested_end": end.isoformat(),
        "earliest": records.first.isoformat() if records.first else "", "latest": records.last.isoformat() if records.last else "",
        "records": records.count, "duplicate_keys": records.duplicates, "expected_slots": expected,
        "matched_slots": matched, "percent": round(100 * matched / expected, 3) if expected else None,
        "gap_count": len(gaps), "missing_intervals_utc": json.dumps(
            [(from_ms(a).isoformat(), from_ms(b).isoformat()) for a, b in gaps], separators=(",", ":")),
        "source_files_validated": sum(bool(item.get("sha256")) and item.get("status") in ("complete_verified", "partial")
                                      for item in attempts),
        "source_bytes": sum(item.get("bytes", 0) for item in attempts),
        "catalog_files": catalog.get("files"), "catalog_first": catalog.get("first"), "catalog_last": catalog.get("last"),
        "estimated_archive_bytes": catalog.get("estimated_bytes"),
        "latest_source_results": json.dumps(sorted(statuses)),
        "notes": series.limitation + ("; 1-minute slots from " + str(cadence) + "s samples" if dataset == "orderbook" else ""),
    }

