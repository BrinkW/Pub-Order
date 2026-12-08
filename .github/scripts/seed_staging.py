"""Seed the staging database after its migrations run (deploy-staging job). Safe to run every deploy.

- Ensures the smoke-test student account exists (SMOKE_EMAIL / SMOKE_PASSWORD) and clears its
  orders, so the per-student order limits (SEC-03) never block the next smoke run.
- If DEMO_KITCHEN_EMAIL / DEMO_KITCHEN_PASSWORD are set, ensures that account exists with the
  kitchen role, for demos on staging.
- The menu itself is seed data in the migrations.

Uses the staging service-role key (STAGING_SERVICE_KEY). It never runs against production:
production has only the grader accounts listed in the README, created once by hand.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

BASE = os.environ["STAGING_SUPABASE_URL"].rstrip("/")
KEY = os.environ["STAGING_SERVICE_KEY"]


def call(method: str, path: str, body: object | None = None) -> tuple[int, object]:
    request = urllib.request.Request(
        f"{BASE}{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={
            "apikey": KEY,
            "Authorization": f"Bearer {KEY}",
            "Content-Type": "application/json",
            "Prefer": "return=minimal",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            text = response.read().decode()
            return response.status, json.loads(text) if text else None
    except urllib.error.HTTPError as error:
        text = error.read().decode()
        try:
            return error.code, json.loads(text)
        except ValueError:
            return error.code, text


def find_user_id(email: str) -> str | None:
    page = 1
    while True:
        status, body = call("GET", f"/auth/v1/admin/users?page={page}&per_page=200")
        if status != 200 or not isinstance(body, dict):
            raise SystemExit(f"Could not list staging users (HTTP {status}).")
        users = body.get("users", [])
        for user in users:
            if str(user.get("email", "")).lower() == email.lower():
                return str(user["id"])
        if len(users) < 200:
            return None
        page += 1


def ensure_user(email: str, password: str) -> str:
    """Create a confirmed account, or reset the password of the existing one. Returns its id."""
    user_id = find_user_id(email)
    if user_id is None:
        account = {"email": email, "password": password, "email_confirm": True}
        status, body = call("POST", "/auth/v1/admin/users", account)
        if status not in (200, 201) or not isinstance(body, dict):
            raise SystemExit(f"Could not create {email} on staging (HTTP {status}).")
        print(f"Created {email}")
        return str(body["id"])
    status, _ = call("PUT", f"/auth/v1/admin/users/{user_id}", {"password": password, "email_confirm": True})
    if status != 200:
        raise SystemExit(f"Could not update {email} on staging (HTTP {status}).")
    print(f"{email} already exists; password synced")
    return user_id


def main() -> None:
    smoke_id = ensure_user(os.environ["SMOKE_EMAIL"], os.environ["SMOKE_PASSWORD"])
    status, _ = call("DELETE", f"/rest/v1/orders?user_id=eq.{urllib.parse.quote(smoke_id)}")
    if status not in (200, 204):
        raise SystemExit(f"Could not clear the smoke account's orders (HTTP {status}).")
    print("Cleared the smoke account's orders")

    status, _ = call("PATCH", "/rest/v1/menu_items?id=not.is.null", {"stock_count": 10})
    if status not in (200, 204):
        raise SystemExit(f"Could not reset the staging menu stock (HTTP {status}).")
    print("Reset the staging menu stock")

    kitchen_email = os.environ.get("DEMO_KITCHEN_EMAIL", "").strip()
    kitchen_password = os.environ.get("DEMO_KITCHEN_PASSWORD", "").strip()
    if kitchen_email and kitchen_password:
        kitchen_id = ensure_user(kitchen_email, kitchen_password)
        status, _ = call("PATCH", f"/rest/v1/profiles?user_id=eq.{urllib.parse.quote(kitchen_id)}", {"role": "kitchen"})
        if status not in (200, 204):
            raise SystemExit(f"Could not grant the kitchen role (HTTP {status}).")
        print(f"{kitchen_email} has the kitchen role")


if __name__ == "__main__":
    try:
        main()
    except KeyError as missing:
        sys.exit(f"Missing setting: {missing}")
