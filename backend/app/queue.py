"""Public queue size and approximate wait time (US-34)."""

from __future__ import annotations

from threading import Lock
from time import monotonic
from typing import Any, cast

from fastapi import APIRouter, HTTPException, Response

from app.auth import get_supabase

router = APIRouter()

QUEUE_CACHE_SECONDS = 5.0
_queue_cache_lock = Lock()
_queue_cache: tuple[float, dict[str, int]] | None = None


def _clear_queue_cache() -> None:
    """Reset the process-local cache (used when isolating tests)."""
    global _queue_cache
    with _queue_cache_lock:
        _queue_cache = None


def load_queue() -> dict[str, int]:
    """Read a short-lived aggregate snapshot without exposing individual orders."""
    global _queue_cache
    with _queue_cache_lock:
        now = monotonic()
        if _queue_cache is not None and now < _queue_cache[0]:
            return _queue_cache[1]

        try:
            rows = cast(list[dict[str, Any]], get_supabase().rpc("queue_snapshot", {}).execute().data)
            row = rows[0]
            orders = int(row["orders_in_queue"])
            minutes = int(row["estimated_wait_minutes"])
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise HTTPException(503, "The queue estimate is temporarily unavailable.") from exc
        except Exception as exc:
            raise HTTPException(503, "The queue estimate is temporarily unavailable.") from exc

        snapshot = {"ordersInQueue": orders, "estimatedWaitMinutes": minutes}
        _queue_cache = (monotonic() + QUEUE_CACHE_SECONDS, snapshot)
        return snapshot


@router.get("/queue")
def read_queue(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return load_queue()
