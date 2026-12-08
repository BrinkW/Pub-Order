from __future__ import annotations

import httpx
import pytest

from app import health


@pytest.fixture
def supabase_env(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://project.supabase.co/")
    monkeypatch.setenv("SUPABASE_KEY", "public-anon-key")
    monkeypatch.setenv("APP_VERSION", "1.0.0-rc1")
    monkeypatch.setenv("APP_COMMIT", "abc1234")


def fake_get(status=200, error=None, calls=None):
    def get(url, **kwargs):
        if calls is not None:
            calls.append((url, kwargs))
        if error:
            raise error
        return httpx.Response(status, request=httpx.Request("GET", url))

    return get


def test_reports_version_commit_and_reachable_database(client, supabase_env, monkeypatch):
    calls = []
    monkeypatch.setattr(health.httpx, "get", fake_get(calls=calls))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {
        "status": "ok",
        "version": "1.0.0-rc1",
        "commit": "abc1234",
        "database": "reachable",
    }
    url, kwargs = calls[0]
    assert url == "https://project.supabase.co/rest/v1/menu_items"
    assert kwargs["params"] == {"select": "id", "limit": "1"}
    assert kwargs["headers"]["apikey"] == "public-anon-key"
    assert kwargs["timeout"] == 3


@pytest.mark.parametrize(
    "get",
    [
        fake_get(error=httpx.ConnectError("connection refused")),
        fake_get(error=httpx.ReadTimeout("timed out")),
        fake_get(status=500),
    ],
    ids=["connection-error", "timeout", "server-error"],
)
def test_unreachable_database_gives_503(client, supabase_env, monkeypatch, get):
    monkeypatch.setattr(health.httpx, "get", get)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["database"] == "unreachable"
    assert response.json()["commit"] == "abc1234"


def test_missing_supabase_settings_skip_the_database_call(client, monkeypatch):
    monkeypatch.delenv("SUPABASE_URL", raising=False)
    monkeypatch.delenv("SUPABASE_KEY", raising=False)
    monkeypatch.delenv("APP_VERSION", raising=False)
    monkeypatch.delenv("APP_COMMIT", raising=False)
    calls = []
    monkeypatch.setattr(health.httpx, "get", fake_get(calls=calls))

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "degraded", "version": "dev", "commit": "dev", "database": "unreachable"}
    assert calls == []


def test_head_works_for_uptime_checkers(client, supabase_env, monkeypatch):
    monkeypatch.setattr(health.httpx, "get", fake_get())

    response = client.head("/health")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"


def test_a_supabase_error_status_counts_as_unreachable(client, supabase_env, monkeypatch, caplog):
    monkeypatch.setattr(health.httpx, "get", fake_get(status=401))

    response = client.get("/health")

    assert response.status_code == 503
    assert "Supabase answered HTTP 401" in [getattr(r, "reason", "") for r in caplog.records]
