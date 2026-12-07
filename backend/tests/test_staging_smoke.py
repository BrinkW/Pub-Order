"""EN-10: the staging smoke script (.github/scripts/staging_smoke.py), run against a fake staging site.

The real script runs in the staging-smoke job against Render. These tests check its logic: that
a healthy site passes, and that each kind of broken deploy fails at the right check.
"""

from __future__ import annotations

import importlib.util
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / ".github" / "scripts" / "staging_smoke.py"
spec = importlib.util.spec_from_file_location("staging_smoke", SCRIPT)
assert spec and spec.loader
smoke = importlib.util.module_from_spec(spec)
sys.modules["staging_smoke"] = smoke  # dataclasses look their module up here
spec.loader.exec_module(smoke)

COMMIT = "c0ffee1234567890"
VERSION = "1.0.0"
EMAIL = "smoke@vanderbilt.edu"
PASSWORD = "right-password"
TOKEN = "session-token-for-smoke"
ORDER_ID = "0a1b2c3d-0000-4000-8000-000000000042"
MENU = [
    {"id": "pub-burger", "swipeType": "Entry", "available": False},
    {"id": "chicken-tenders", "swipeType": "Entry", "available": True},
    {"id": "straight-cut-fries", "swipeType": "Side", "available": True},
    {"id": "sweet-tea", "swipeType": "Drink", "available": True},
]


class FakeStaging:
    """A stand-in for the deployed app and its Supabase Auth, with switches to break each part."""

    def __init__(self):
        self.commit = COMMIT
        self.database = "reachable"
        self.menu = [dict(item) for item in MENU]
        self.order_status = 201
        self.calls: list[tuple[str, str, dict]] = []
        self.request_ids: list[str] = []
        self.cancelled = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body, content_type="application/json", headers=None):
                data = body if isinstance(body, str) else json.dumps(body)
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(data.encode())

            def body(self):
                length = int(self.headers.get("Content-Length") or 0)
                return json.loads(self.rfile.read(length)) if length else {}

            def signed_in(self):
                return self.headers.get("Authorization") == f"Bearer {TOKEN}"

            def handle_any(self):
                payload = self.body() if self.command == "POST" else {}
                fake.calls.append((self.command, self.path, payload))
                fake.request_ids.append(self.headers.get("X-Request-ID", ""))
                route = (self.command, self.path)
                if route == ("GET", "/api/health"):
                    ok = fake.database == "reachable"
                    return self.reply(200 if ok else 503, {
                        "status": "ok" if ok else "degraded", "version": VERSION,
                        "commit": fake.commit, "database": fake.database,
                    }, headers={"X-Request-ID": "abc"})
                if route == ("GET", "/"):
                    return self.reply(200, "<html><title>Pub-Order</title></html>", "text/html")
                if route == ("GET", "/config.js"):
                    config = {"supabaseUrl": f"{fake.url}/sb", "supabaseKey": "public-anon"}
                    return self.reply(200, "window.__PUB_ORDER_CONFIG__ = " + json.dumps(config) + ";",
                                      "application/javascript")
                if route == ("POST", "/sb/auth/v1/token?grant_type=password"):
                    if self.headers.get("apikey") != "public-anon" or payload.get("password") != PASSWORD:
                        return self.reply(400, {"error": "invalid_grant"})
                    return self.reply(200, {"access_token": TOKEN})
                if route == ("GET", "/api/me"):
                    if not self.signed_in():
                        return self.reply(401, {"detail": "Sign in required."})
                    return self.reply(200, {"id": "u1", "email": EMAIL, "role": "student"})
                if route == ("GET", "/api/menu"):
                    return self.reply(200, fake.menu)
                if not self.signed_in():
                    return self.reply(401, {"detail": "Sign in required."})
                order = {"id": ORDER_ID, "status": "Cancelled" if fake.cancelled else "Received"}
                if route == ("POST", "/api/orders"):
                    return self.reply(fake.order_status, order if fake.order_status == 201 else {"detail": "no"})
                if route == ("GET", f"/api/orders/{ORDER_ID}"):
                    return self.reply(200, order)
                if route == ("GET", "/api/orders?limit=5"):
                    return self.reply(200, [order])
                if route == ("POST", f"/api/orders/{ORDER_ID}/cancel"):
                    fake.cancelled = True
                    return self.reply(200, {"id": ORDER_ID, "status": "Cancelled"})
                return self.reply(404, {"detail": "not found"})

            do_GET = handle_any
            do_POST = handle_any

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def staging():
    fake = FakeStaging()
    yield fake
    fake.close()


def run_smoke(staging, tmp_path, monkeypatch, password=PASSWORD):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    lines: list[str] = []
    passed = smoke.run(smoke.Smoke(staging.url, COMMIT, VERSION, EMAIL, password), lines.append)
    return passed, lines, summary.read_text()


def test_a_healthy_deploy_passes_every_check(staging, tmp_path, monkeypatch):
    passed, lines, summary = run_smoke(staging, tmp_path, monkeypatch)

    assert passed, lines
    assert [line.split(":")[0] for line in lines] == ["PASS health", "PASS site", "PASS login", "PASS order"]
    placed = next(body for method, path, body in staging.calls if (method, path) == ("POST", "/api/orders"))
    assert placed["swipes"] == 1
    assert [item["id"] for item in placed["items"]] == ["chicken-tenders", "sweet-tea"]  # skips the sold-out burger
    assert staging.cancelled, "the smoke order must be cancelled afterwards"
    assert "Staging smoke tests: passed" in summary
    assert all(rid.startswith("smoke-") for rid in staging.request_ids)
    assert TOKEN not in "\n".join(lines) and TOKEN not in summary


def test_a_stale_deploy_fails_the_health_check_and_skips_the_rest(staging, tmp_path, monkeypatch):
    staging.commit = "0ld0ld0ld"

    passed, lines, summary = run_smoke(staging, tmp_path, monkeypatch)

    assert not passed
    assert lines == [f"FAIL health: staging runs commit 0ld0ld0ld, expected {COMMIT}"]
    assert "| login | skipped |" in summary and "| order | skipped |" in summary
    assert not any(path.startswith("/sb/") for _, path, _ in staging.calls)


def test_an_unreachable_database_fails_health(staging, tmp_path, monkeypatch):
    staging.database = "unreachable"

    passed, lines, _ = run_smoke(staging, tmp_path, monkeypatch)

    assert not passed
    assert lines[0].startswith("FAIL health: /api/health returned HTTP 503")


def test_a_broken_sign_in_fails_login(staging, tmp_path, monkeypatch):
    passed, lines, summary = run_smoke(staging, tmp_path, monkeypatch, password="wrong")

    assert not passed
    assert lines[-1] == "FAIL login: sign-in failed with HTTP 400"
    assert "| order | skipped |" in summary
    assert "wrong" not in summary


def test_a_failed_order_fails_the_order_check(staging, tmp_path, monkeypatch):
    staging.order_status = 503

    passed, lines, _ = run_smoke(staging, tmp_path, monkeypatch)

    assert not passed
    assert lines[-1].startswith("FAIL order: placing an order returned HTTP 503")


def test_a_menu_with_no_drink_fails_the_order_check(staging, tmp_path, monkeypatch):
    staging.menu = [item for item in MENU if item["swipeType"] != "Drink"]

    passed, lines, _ = run_smoke(staging, tmp_path, monkeypatch)

    assert not passed
    assert lines[-1] == "FAIL order: no available Drink on the menu, so no order can be placed"


def test_failures_are_github_annotations_in_ci(staging, tmp_path, monkeypatch):
    staging.commit = "0ld0ld0ld"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "s.md"))
    lines: list[str] = []

    smoke.run(smoke.Smoke(staging.url, COMMIT, VERSION, EMAIL, PASSWORD), lines.append)

    assert lines[0].startswith("::error title=staging smoke: health::")


def test_main_needs_the_smoke_account(monkeypatch, capsys):
    monkeypatch.delenv("SMOKE_EMAIL", raising=False)
    monkeypatch.delenv("SMOKE_PASSWORD", raising=False)

    assert smoke.main(["staging_smoke.py", "https://x", COMMIT, VERSION]) == 2
    assert smoke.main(["staging_smoke.py"]) == 2
