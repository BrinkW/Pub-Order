"""Structured logs (EN-12): one JSON object per line, each tagged with the request it belongs to.

Every request gets a request ID. A caller (or a proxy) may send its own in `X-Request-ID`;
otherwise one is generated. The ID is echoed in the response's `X-Request-ID` header, put on
every log line written while that request runs, and given to the browser with any 500 error,
so a reported problem can be found in the Render logs by searching for its ID.

Each request also writes one access line (logger `pub_order.request`) whose level follows the
outcome: INFO for success, WARNING for 4xx, ERROR for 5xx. Health checks are logged at DEBUG
when they pass, because Render and the monitor call them constantly.

What is never logged: query strings, headers, request or response bodies (tokens and
passwords travel in those, SEC-04), and no personal data such as client IP addresses.

Settings: LOG_LEVEL (DEBUG, INFO, WARNING, ERROR; default INFO) and LOG_FORMAT (json, the
default, or text for reading logs in a local terminal).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
REQUEST_ID_HEADER = "X-Request-ID"
# Accept a caller's ID only if it is short and plain, so it can't inject text into the logs.
VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
LOGGER_NAME = "pub_order"
access_log = logging.getLogger("pub_order.request")
error_log = logging.getLogger("pub_order.error")

# Attributes every LogRecord has. Anything else on a record came from `extra=` and is a field.
_STANDARD_ATTRS = set(vars(logging.LogRecord("", 0, "", 0, "", None, None))) | {"message", "asctime", "request_id"}
_base_factory = logging.getLogRecordFactory()


def _record_with_request_id(*args: Any, **kwargs: Any) -> logging.LogRecord:
    """Stamp each record with the current request's ID when it is created, not when it is printed."""
    record = _base_factory(*args, **kwargs)
    record.request_id = request_id_var.get()
    return record


class JsonFormatter(logging.Formatter):
    """One JSON object per line: time, level, logger, request_id, message, then any extra fields."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }
        for key, value in vars(record).items():
            if key not in _STANDARD_ATTRS and key not in entry:
                entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


class TextFormatter(logging.Formatter):
    """The same information on one readable line, for local development (LOG_FORMAT=text)."""

    def format(self, record: logging.LogRecord) -> str:
        fields = " ".join(
            f"{key}={value}" for key, value in vars(record).items() if key not in _STANDARD_ATTRS
        )
        request_id = getattr(record, "request_id", "-")
        line = f"{record.levelname:<7} [{request_id}] {record.name}: {record.getMessage()}"
        if fields:
            line += f" ({fields})"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def configure_logging() -> None:
    """Send the app's logs (logger `pub_order` and its children) to stdout. Safe to call twice."""
    logging.setLogRecordFactory(_record_with_request_id)
    logger = logging.getLogger(LOGGER_NAME)
    level_name = os.environ.get("LOG_LEVEL", "INFO").strip().upper()
    logger.setLevel(getattr(logging, level_name, logging.INFO))
    text = os.environ.get("LOG_FORMAT", "json").strip().lower() == "text"
    formatter: logging.Formatter = TextFormatter() if text else JsonFormatter()
    for handler in logger.handlers:
        if getattr(handler, "pub_order_handler", False):
            handler.setFormatter(formatter)
            return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(formatter)
    handler.pub_order_handler = True  # type: ignore[attr-defined]
    logger.addHandler(handler)


def new_request_id(incoming: str | None) -> str:
    if incoming and VALID_REQUEST_ID.match(incoming):
        return incoming
    return uuid.uuid4().hex


def access_level(path: str, status: int) -> int:
    if status >= 500:
        return logging.ERROR
    if status >= 400:
        return logging.WARNING
    if path.endswith("/health"):
        return logging.DEBUG
    return logging.INFO


async def request_context(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    """Give the request an ID, log its outcome, and turn an unhandled error into a logged 500."""
    request_id = new_request_id(request.headers.get(REQUEST_ID_HEADER))
    token = request_id_var.set(request_id)
    started = time.perf_counter()
    path = request.url.path  # the path only: query strings can carry tokens
    try:
        try:
            response = await call_next(request)
        except Exception:
            error_log.exception(
                "unhandled error", extra={"method": request.method, "path": path},
            )
            response = JSONResponse(
                {"detail": "Something went wrong. Please try again.", "requestId": request_id},
                status_code=500,
            )
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        response.headers[REQUEST_ID_HEADER] = request_id
        access_log.log(
            access_level(path, response.status_code),
            "%s %s %s", request.method, path, response.status_code,
            extra={
                "method": request.method,
                "path": path,
                "status": response.status_code,
                "duration_ms": duration_ms,
            },
        )
        return response
    finally:
        request_id_var.reset(token)
