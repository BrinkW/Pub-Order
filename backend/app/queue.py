"""Public queue size and approximate wait time (US-34)."""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, HTTPException, Response

from app.auth import get_supabase

router = APIRouter()


def load_queue() -> dict[str, int]:
    """Read the aggregate snapshot; the database function never returns individual orders."""
    try:
        rows = cast(list[dict[str, Any]], get_supabase().rpc("queue_snapshot", {}).execute().data)
        row = rows[0]
        orders = int(row["orders_in_queue"])
        minutes = int(row["estimated_wait_minutes"])
    except (IndexError, KeyError, TypeError, ValueError) as exc:
        raise HTTPException(503, "The queue estimate is temporarily unavailable.") from exc
    except Exception as exc:
        raise HTTPException(503, "The queue estimate is temporarily unavailable.") from exc
    return {"ordersInQueue": orders, "estimatedWaitMinutes": minutes}


@router.get("/queue")
def read_queue(response: Response):
    response.headers["Cache-Control"] = "no-store"
    return load_queue()
