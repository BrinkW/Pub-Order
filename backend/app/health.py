"""Health check for the host and the release pipeline: version, commit and database reachability.

GET and HEAD both work: Render, the deploy scripts and the monitor send GET, and many uptime
checkers send HEAD. A failed database check is logged as a WARNING with its reason, so an alert
from the monitor can be matched to a log line in Render by its request ID.
"""

from __future__ import annotations

import logging
import os

import httpx
from fastapi import APIRouter, Response

from app.config import get_settings

router = APIRouter()
logger = logging.getLogger("pub_order.health")


def database_check() -> str | None:
    """Read one public menu row through PostgREST with the anon key. No user data is touched.

    Returns None when the database answered, otherwise a short reason for the logs."""
    settings = get_settings()
    if not settings.supabase_configured:
        return "SUPABASE_URL or SUPABASE_KEY is not set"
    try:
        response = httpx.get(
            f"{settings.supabase_url.rstrip('/')}/rest/v1/menu_items",
            params={"select": "id", "limit": "1"},
            headers={"apikey": settings.supabase_key, "Authorization": f"Bearer {settings.supabase_key}"},
            timeout=3,
        )
    except httpx.HTTPError as exc:
        return f"{type(exc).__name__} calling Supabase"
    if response.status_code != 200:
        return f"Supabase answered HTTP {response.status_code}"
    return None


@router.api_route("/health", methods=["GET", "HEAD"])
def health(response: Response):
    response.headers["Cache-Control"] = "no-store"
    problem = database_check()
    if problem:
        response.status_code = 503
        logger.warning("health check: database unreachable", extra={"event": "health_degraded", "reason": problem})
    return {
        "status": "ok" if problem is None else "degraded",
        "version": os.environ.get("APP_VERSION", "dev"),
        "commit": os.environ.get("APP_COMMIT", "dev"),
        "database": "reachable" if problem is None else "unreachable",
    }
