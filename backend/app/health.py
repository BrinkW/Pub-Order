"""Health check for the host and the release pipeline: version, commit and database reachability."""

from __future__ import annotations

import os

import httpx
from fastapi import APIRouter, Response

from app.config import get_settings

router = APIRouter()


def database_reachable() -> bool:
    """Read one public menu row through PostgREST with the anon key. No user data is touched."""
    settings = get_settings()
    if not settings.supabase_configured:
        return False
    try:
        response = httpx.get(
            f"{settings.supabase_url.rstrip('/')}/rest/v1/menu_items",
            params={"select": "id", "limit": "1"},
            headers={"apikey": settings.supabase_key, "Authorization": f"Bearer {settings.supabase_key}"},
            timeout=3,
        )
    except httpx.HTTPError:
        return False
    return response.status_code == 200


@router.get("/health")
def health(response: Response):
    response.headers["Cache-Control"] = "no-store"
    reachable = database_reachable()
    if not reachable:
        response.status_code = 503
    return {
        "status": "ok" if reachable else "degraded",
        "version": os.environ.get("APP_VERSION", "dev"),
        "commit": os.environ.get("APP_COMMIT", "dev"),
        "database": "reachable" if reachable else "unreachable",
    }
