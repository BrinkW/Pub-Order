"""Post-deploy smoke tests against a deployed site (the staging-smoke job in tests.yml, EN-10).

Usage: staging_smoke.py <site URL> <expected commit SHA> <expected version>
Needs SMOKE_EMAIL and SMOKE_PASSWORD: the staging-only student account that seed_staging.py
creates. Uses only the standard library, so the job needs no install step.

Checks, in order (it stops at the first failure, because later checks depend on earlier ones):
  1. health  - /api/health answers 200, reports this commit and version, a reachable database,
               and an X-Request-ID header (structured logging is live).
  2. site    - the page loads, and /config.js hands the browser a Supabase URL and public key.
  3. login   - the smoke account signs in through Supabase Auth with that public key, /api/me
               returns it as a student, and /api/me without a token is refused with 401.
  4. order   - places a one-swipe order (first available entree and drink) through /api/orders,
               reads it back by id and in the order history, then cancels it so the kitchen
               board stays clean.

Every request sends X-Request-ID smoke-<run>-<check>, so a failure can be found in the Render
logs. The results table is also written to the job summary. The access token is never printed.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

RUN = os.environ.get("GITHUB_RUN_ID", "local")
TIMEOUT = 60  # seconds per request; a sleeping free Render instance can be slow to answer


class SmokeFailure(Exception):
    pass


@dataclass
class Reply:
    status: int
    headers: dict[str, str]
    text: str

    def json(self) -> Any:
        try:
            return json.loads(self.text)
        except ValueError as exc:
            raise SmokeFailure(f"expected JSON, got: {self.text[:200]!r}") from exc


def request(method: str, url: str, check: str, body: object | None = None,
            headers: dict[str, str] | None = None, attempts: int = 3) -> Reply:
    """One HTTP call. Connection errors are retried; an HTTP error status is returned, not raised."""
    data = None if body is None else json.dumps(body).encode()
    all_headers = {"X-Request-ID": f"smoke-{RUN}-{check}", "Accept": "application/json", **(headers or {})}
    if data is not None:
        all_headers["Content-Type"] = "application/json"
    last_error: Exception | None = None
    for attempt in range(attempts):
        req = urllib.request.Request(url, data=data, method=method, headers=all_headers)
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as response:  # noqa: S310 (URL is ours)
                return Reply(response.status, {k.lower(): v for k, v in response.headers.items()},
                             response.read().decode())
        except urllib.error.HTTPError as error:
            return Reply(error.code, {k.lower(): v for k, v in error.headers.items()}, error.read().decode())
        except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
            last_error = error
            time.sleep(5 * (attempt + 1))
    raise SmokeFailure(f"{method} {url} failed after {attempts} attempts: {last_error}")


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeFailure(message)


class Smoke:
    def __init__(self, site: str, commit: str, version: str, email: str, password: str):
        self.site = site.rstrip("/")
        self.api = f"{self.site}/api"
        self.commit = commit
        self.version = version
        self.email = email
        self.password = password
        self.supabase_url = ""
        self.public_key = ""
        self.token = ""
        self.order_id = ""

    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def health(self) -> str:
        reply = request("GET", f"{self.api}/health", "health")
        expect(reply.status == 200, f"/api/health returned HTTP {reply.status}: {reply.text[:200]}")
        body = reply.json()
        expect(body.get("commit") == self.commit, f"staging runs commit {body.get('commit')}, expected {self.commit}")
        expect(body.get("version") == self.version, f"staging reports version {body.get('version')}, "
                                                    f"expected {self.version}")
        expect(body.get("database") == "reachable", "the database is unreachable")
        expect(bool(reply.headers.get("x-request-id")), "no X-Request-ID header: request logging is not live")
        return f"{body['version']} at {self.commit[:7]}, database reachable"

    def site_and_config(self) -> str:
        page = request("GET", f"{self.site}/", "page", headers={"Accept": "text/html"})
        expect(page.status == 200 and "<title>Pub-Order</title>" in page.text, f"the page returned HTTP {page.status}")
        config = request("GET", f"{self.site}/config.js", "config", headers={"Accept": "application/javascript"})
        expect(config.status == 200, f"/config.js returned HTTP {config.status}")
        prefix = "window.__PUB_ORDER_CONFIG__ = "
        expect(config.text.startswith(prefix), "/config.js is not the runtime config script")
        settings = json.loads(config.text[len(prefix):].rstrip().rstrip(";"))
        self.supabase_url = str(settings.get("supabaseUrl", "")).rstrip("/")
        self.public_key = str(settings.get("supabaseKey", ""))
        expect(self.supabase_url.startswith(("https://", "http://")) and bool(self.public_key),
               "/config.js has no Supabase URL or public key")
        return f"page loads; browser config points at {self.supabase_url}"

    def login(self) -> str:
        reply = request(
            "POST", f"{self.supabase_url}/auth/v1/token?grant_type=password", "login",
            body={"email": self.email, "password": self.password},
            headers={"apikey": self.public_key},
        )
        expect(reply.status == 200, f"sign-in failed with HTTP {reply.status}")
        self.token = str(reply.json().get("access_token", ""))
        expect(bool(self.token), "sign-in returned no access token")
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::add-mask::{self.token}")
        me = request("GET", f"{self.api}/me", "me", headers=self.auth())
        expect(me.status == 200, f"/api/me with the new session returned HTTP {me.status}")
        account = me.json()
        expect(str(account.get("email", "")).lower() == self.email.lower(), "/api/me returned a different account")
        expect(account.get("role") == "student", f"the smoke account is a {account.get('role')}, expected student")
        guest = request("GET", f"{self.api}/me", "me-guest")
        expect(guest.status == 401, f"/api/me without a token returned HTTP {guest.status}, expected 401")
        return "signed in as the smoke student; /api/me without a token is refused (401)"

    def order(self) -> str:
        menu = request("GET", f"{self.api}/menu", "menu")
        expect(menu.status == 200, f"/api/menu returned HTTP {menu.status}")
        items = [item for item in menu.json() if item.get("available")]
        meal = []
        for kind in ("Entry", "Drink"):
            choice = next((item for item in items if item.get("swipeType") == kind), None)
            expect(choice is not None, f"no available {kind} on the menu, so no order can be placed")
            assert choice is not None
            meal.append({"id": choice["id"], "quantity": 1, "expectedSwipeType": kind, "customizations": []})
        placed = request("POST", f"{self.api}/orders", "order",
                         body={"swipes": 1, "items": meal, "idempotencyKey": str(uuid.uuid4())},
                         headers=self.auth())
        expect(placed.status == 201, f"placing an order returned HTTP {placed.status}: {placed.text[:300]}")
        order = placed.json()
        self.order_id = str(order.get("id", ""))
        expect(order.get("status") == "Received", f"the new order is {order.get('status')}, expected Received")
        read = request("GET", f"{self.api}/orders/{self.order_id}", "order-read", headers=self.auth())
        expect(read.status == 200 and read.json().get("id") == self.order_id, "the order could not be read back")
        history = request("GET", f"{self.api}/orders?limit=5", "order-history", headers=self.auth())
        expect(history.status == 200 and any(o.get("id") == self.order_id for o in history.json()),
               "the new order is missing from the order history")
        cancelled = request("POST", f"{self.api}/orders/{self.order_id}/cancel", "order-cancel", headers=self.auth())
        expect(cancelled.status == 200 and cancelled.json().get("status") == "Cancelled",
               f"cancelling the smoke order returned HTTP {cancelled.status}")
        names = " + ".join(item["id"] for item in meal)
        return f"placed order {self.order_id[:8]} ({names}), read it back and in history, cancelled it"


def run(smoke: Smoke, write: Callable[[str], None] = print) -> bool:
    checks = [
        ("health", smoke.health),
        ("site", smoke.site_and_config),
        ("login", smoke.login),
        ("order", smoke.order),
    ]
    rows: list[tuple[str, str, str]] = []
    passed = True
    for name, check in checks:
        if not passed:
            rows.append((name, "skipped", "an earlier check failed"))
            continue
        try:
            detail = check()
            rows.append((name, "pass", detail))
            write(f"PASS {name}: {detail}")
        except SmokeFailure as failure:
            passed = False
            rows.append((name, "FAIL", str(failure)))
            write(f"::error title=staging smoke: {name}::{failure}" if os.environ.get("GITHUB_ACTIONS")
                  else f"FAIL {name}: {failure}")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as summary:
            summary.write(f"### Staging smoke tests: {'passed' if passed else 'FAILED'}\n\n")
            summary.write(f"Site: {smoke.site}, commit `{smoke.commit}`, version `{smoke.version}`\n\n")
            summary.write("| Check | Result | Detail |\n|---|---|---|\n")
            for name, result, detail in rows:
                summary.write(f"| {name} | {result} | {detail} |\n")
            summary.write(f"\nRequest IDs start with `smoke-{RUN}-`; search the Render logs for them.\n")
    return passed


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print(__doc__)
        return 2
    email = os.environ.get("SMOKE_EMAIL", "")
    password = os.environ.get("SMOKE_PASSWORD", "")
    if not email or not password:
        print("SMOKE_EMAIL and SMOKE_PASSWORD must be set (staging environment secrets).", file=sys.stderr)
        return 2
    return 0 if run(Smoke(argv[1], argv[2], argv[3], email, password)) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
