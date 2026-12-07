"""EN-12: structured JSON logs with request IDs and levels, and no secrets in them."""

from __future__ import annotations

import json
import logging

import httpx
import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from app import health, logs
from app.main import app

SECRET_TOKEN = "eyJ-not-a-real-token-but-it-must-never-be-logged"


def access_records(caplog):
    return [record for record in caplog.records if record.name == "pub_order.request"]


def as_json(record: logging.LogRecord) -> dict:
    return json.loads(logs.JsonFormatter().format(record))


def test_every_response_carries_a_generated_request_id(client):
    first = client.get("/orders")
    second = client.get("/orders")

    assert len(first.headers["x-request-id"]) == 32
    assert first.headers["x-request-id"] != second.headers["x-request-id"]


def test_a_well_formed_incoming_request_id_is_kept(client):
    response = client.get("/orders", headers={"X-Request-ID": "smoke-run-1234"})

    assert response.headers["x-request-id"] == "smoke-run-1234"


@pytest.mark.parametrize("incoming", ["short", "has spaces in it", "quote\"injection-attempt", "x" * 65])
def test_a_malformed_incoming_request_id_is_replaced(client, incoming):
    response = client.get("/orders", headers={"X-Request-ID": incoming})

    assert response.headers["x-request-id"] != incoming
    assert len(response.headers["x-request-id"]) == 32


def test_access_line_is_json_with_request_id_status_and_duration(client, caplog):
    caplog.set_level(logging.DEBUG, logger="pub_order")

    response = client.get("/orders", headers={"X-Request-ID": "trace-abcdef12"})

    [record] = access_records(caplog)
    entry = as_json(record)
    assert entry["request_id"] == "trace-abcdef12" == response.headers["x-request-id"]
    assert entry["level"] == "WARNING"  # a 401 is a client error
    assert entry["method"] == "GET"
    assert entry["path"] == "/orders"
    assert entry["status"] == 401
    assert isinstance(entry["duration_ms"], float)
    assert entry["logger"] == "pub_order.request"
    assert "T" in entry["time"] and entry["time"].endswith("+00:00")


def test_the_security_line_for_the_same_request_shares_its_request_id(client, caplog):
    caplog.set_level(logging.DEBUG, logger="pub_order")

    client.get("/orders", headers={"X-Request-ID": "trace-shared-01"})

    security = [r for r in caplog.records if r.name == "pub_order.security"]
    assert [as_json(r)["request_id"] for r in security] == ["trace-shared-01"]
    assert as_json(security[0])["event"] == "refused_request"


@pytest.mark.parametrize(
    ("path", "status", "level"),
    [
        ("/menu", 200, logging.INFO),
        ("/orders", 401, logging.WARNING),
        ("/orders", 503, logging.ERROR),
        ("/health", 200, logging.DEBUG),
        ("/health", 503, logging.ERROR),
    ],
)
def test_access_level_follows_the_outcome(path, status, level):
    assert logs.access_level(path, status) == level


def test_tokens_and_query_strings_never_reach_the_logs(client, caplog):
    caplog.set_level(logging.DEBUG, logger="pub_order")

    client.get(f"/orders?token={SECRET_TOKEN}", headers={"Authorization": f"Bearer {SECRET_TOKEN}"})

    text = "\n".join(logs.JsonFormatter().format(record) for record in caplog.records)
    assert SECRET_TOKEN not in text
    assert "token=" not in text
    assert "Bearer" not in text


def test_an_unhandled_error_is_logged_with_its_trace_and_returns_the_request_id(caplog):
    router = APIRouter()

    @router.get("/__boom")
    def boom():
        raise RuntimeError("kaboom")

    app.include_router(router)
    caplog.set_level(logging.DEBUG, logger="pub_order")
    try:
        response = TestClient(app).get("/__boom", headers={"X-Request-ID": "trace-boom-0001"})
    finally:
        app.router.routes[:] = [route for route in app.router.routes if getattr(route, "path", "") != "/__boom"]

    assert response.status_code == 500
    assert response.json() == {"detail": "Something went wrong. Please try again.", "requestId": "trace-boom-0001"}
    assert response.headers["x-request-id"] == "trace-boom-0001"
    [error] = [r for r in caplog.records if r.name == "pub_order.error"]
    entry = as_json(error)
    assert entry["level"] == "ERROR"
    assert entry["request_id"] == "trace-boom-0001"
    assert "RuntimeError: kaboom" in entry["exception"]
    [access] = access_records(caplog)
    assert access.levelno == logging.ERROR and as_json(access)["status"] == 500


def test_a_failed_health_check_logs_a_warning_with_the_reason_and_request_id(client, caplog, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co")
    monkeypatch.setenv("SUPABASE_KEY", "public-anon-key")

    def refuse(url, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(health.httpx, "get", refuse)
    caplog.set_level(logging.DEBUG, logger="pub_order")

    client.get("/health", headers={"X-Request-ID": "monitor-run-77"})

    [warning] = [r for r in caplog.records if r.name == "pub_order.health"]
    entry = as_json(warning)
    assert entry["level"] == "WARNING"
    assert entry["request_id"] == "monitor-run-77"
    assert entry["reason"] == "ConnectError calling Supabase"
    assert "public-anon-key" not in json.dumps(entry)


def test_log_level_and_text_format_come_from_the_environment(monkeypatch):
    logger = logging.getLogger("pub_order")
    before = logger.level
    try:
        monkeypatch.setenv("LOG_LEVEL", "warning")
        monkeypatch.setenv("LOG_FORMAT", "text")
        logs.configure_logging()
        handlers = [h for h in logger.handlers if getattr(h, "pub_order_handler", False)]

        assert logger.level == logging.WARNING
        assert len(handlers) == 1  # configuring twice doesn't add a second handler
        assert isinstance(handlers[0].formatter, logs.TextFormatter)
        record = logging.LogRecord("pub_order.x", logging.WARNING, __file__, 1, "hello %s", ("there",), None)
        assert "WARNING" in handlers[0].formatter.format(record)
        assert "hello there" in handlers[0].formatter.format(record)
    finally:
        monkeypatch.delenv("LOG_LEVEL")
        monkeypatch.delenv("LOG_FORMAT")
        logs.configure_logging()
        logger.setLevel(before)


def test_an_unknown_log_level_falls_back_to_info(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "chatty")
    try:
        logs.configure_logging()
        assert logging.getLogger("pub_order").level == logging.INFO
    finally:
        monkeypatch.delenv("LOG_LEVEL")
        logs.configure_logging()
