"""Bounded HTTP retries and reconnecting WebSocket transport."""

import logging
import time
from datetime import datetime, timezone

import httpx
from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

LOG = logging.getLogger(__name__)
HTTPError = httpx.HTTPError


def http_client(base_url, *, timeout=10):
    return httpx.Client(base_url=base_url, timeout=timeout)


def utc_now():
    return datetime.now(timezone.utc)


def request_json(client, path, params, *, on_response, response_code, retry_codes, provider, label):
    """Report each response to the caller before validating or retrying it."""
    for attempt in range(3):
        try:
            response = client.get(path, params=params)
        except httpx.TransportError:
            if attempt == 2:
                raise
            LOG.warning("Retrying transport failure for %s", label)
            time.sleep(2 ** attempt)
            continue
        received = utc_now()
        try:
            payload = response.json()
        except ValueError:
            payload = {"status": response.status_code, "body": response.text}
        reference = on_response(payload, received)
        code = response_code(payload)
        if attempt < 2 and (response.status_code == 429 or response.status_code >= 500 or code in retry_codes):
            retry_after = response.headers.get("Retry-After", "")
            delay = int(retry_after) if retry_after.isdecimal() else 0
            if delay > 10:
                response.raise_for_status()
                raise ValueError(f"{provider} requested an extended rate-limit cooldown in {reference}")
            LOG.warning("Retrying %s after HTTP %s, %s code %s", label, response.status_code, provider, code)
            time.sleep(max(2 ** attempt, delay))
            continue
        response.raise_for_status()
        if code != 0:
            raise ValueError(f"{provider} error {code} in {reference}")
        return payload, received, reference


def stream_with_reconnect(url, consume, deadline, stop, *, label):
    delay = 1
    while not stop.is_set() and time.monotonic() < deadline:
        started = time.monotonic()
        try:
            with connect(url, open_timeout=10, close_timeout=2) as socket:
                consume(socket)
                return True
        except (OSError, HTTPError, WebSocketException, ValueError, TypeError, KeyError, ArithmeticError):
            LOG.exception("%s connection interrupted; next connection requires a new snapshot", label)
            if time.monotonic() - started >= 30:
                delay = 1
            stop.wait(max(0, min(delay, deadline - time.monotonic())))
            delay = min(30, delay * 2)
    return False
