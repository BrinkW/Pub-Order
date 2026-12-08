"""Placing and reading a student's orders (US3; the read endpoints also serve US4 and US6).

The database only accepts orders through the place_order() function, which re-checks the
meal and saves the order with its items in one transaction. Requests act as the signed-in
student, so row-level security applies."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.security import HTTPAuthorizationCredentials
from postgrest import SyncPostgrestClient
from postgrest.constants import DEFAULT_POSTGREST_CLIENT_HEADERS
from postgrest.exceptions import APIError
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.auth import bearer, get_current_user
from app.config import get_settings
from app.customizations import customization_text
from app.menu import CheckoutRequest, review_cart

router = APIRouter()

ORDER_COLUMNS = (
    "id,status,swipes,created_at,scheduled_for,student_email,"
    "order_items(menu_item_id,name,swipe_type,quantity,customization)"
)
TYPE_ORDER = ["Entry", "Side", "Drink"]
MAX_ORDER_PAGE = 100  # most orders one list request returns (the kitchen board uses the default)
INVALID_ORDER = "22023"  # errcode raised by place_order() for a meal it won't accept
WRONG_STATE = "55000"  # errcode for a cancel that is too late, or a status change to a cancelled order
TOO_MANY_ORDERS = "PT429"  # errcode from place_order() when a student hits an order limit (SEC-03)
DEFAULT_STOCK = 10
BAD_PICKUP = "PT422"  # errcode from place_scheduled_order() for a pickup time outside the window (US-35)
PICKUP_MESSAGES = {
    "pickup_too_soon": "Choose a pickup time at least 10 minutes from now.",
    "pickup_too_far": "Pickup can be scheduled up to 7 days ahead.",
}
ORDER_LIMIT_MESSAGES = {
    "open_orders": "You already have 3 orders in progress. Pick one up or cancel one before ordering again.",
    "recent_orders": "You've placed 5 orders in the last 10 minutes. Please wait a few minutes and try again.",
}
TOO_LATE_TO_CANCEL = {
    "Preparing": "The kitchen has already started this order, so it can't be cancelled.",
    "Ready": "This order is ready for pickup, so it can't be cancelled.",
    "Collected": "This order has already been picked up, so it can't be cancelled.",
}


class PlaceOrderRequest(CheckoutRequest):
    model_config = ConfigDict(extra="forbid")
    idempotencyKey: UUID
    scheduledFor: datetime | None = None

    @field_validator("scheduledFor")
    @classmethod
    def valid_schedule(cls, value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("scheduledFor needs a timezone.")
        # The pickup window is checked in place_order, after a retry has had the chance to
        # return its saved order: a retry must not fail because its pickup time is now too soon.
        return value.astimezone(timezone.utc)


def pickup_problem(scheduled: datetime | None) -> str | None:
    """Why a new order's pickup time is not allowed, or None if it is."""
    if scheduled is None:
        return None
    now = datetime.now(timezone.utc)
    if scheduled < now + timedelta(minutes=10):
        return PICKUP_MESSAGES["pickup_too_soon"]
    if scheduled > now + timedelta(days=7):
        return PICKUP_MESSAGES["pickup_too_far"]
    return None


class OrderStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["Received", "Preparing", "Ready", "Collected"]


class AvailabilityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    available: bool


def user_client(token: str) -> SyncPostgrestClient:
    """A database client that acts as the signed-in student."""
    settings = get_settings()
    return SyncPostgrestClient(
        f"{settings.supabase_url}/rest/v1",
        headers={
            **DEFAULT_POSTGREST_CLIENT_HEADERS,
            "apikey": settings.supabase_key,
            "Authorization": f"Bearer {token}",
        },
    )


def access_token(credentials: HTTPAuthorizationCredentials | None) -> str:
    if credentials is None:
        raise HTTPException(401, "Sign in required.")
    return credentials.credentials


def fetch_role(token: str, user_id: str) -> str:
    """The account's role. A missing profile is a student; only the profiles table can say kitchen."""
    try:
        rows = cast(
            list[dict[str, Any]],
            user_client(token).from_("profiles").select("role").eq("user_id", user_id).execute().data,
        )
    except APIError as exc:
        # The role table is added by migration. Until that runs, every account stays a student.
        if exc.code in {"42P01", "PGRST205"}:
            return "student"
        raise
    return "kitchen" if rows and rows[0].get("role") == "kitchen" else "student"


def require_kitchen(token: str, user_id: str) -> None:
    if fetch_role(token, user_id) != "kitchen":
        raise HTTPException(403, "Kitchen access required.")


def order_json(row: dict[str, Any]) -> dict[str, Any]:
    items = sorted(
        row.get("order_items") or [],
        key=lambda item: (TYPE_ORDER.index(item["swipe_type"]), item["name"]),
    )
    result = {
        "id": row["id"],
        "status": row["status"],
        "swipes": row["swipes"],
        "createdAt": row["created_at"],
        "items": [
            {"id": item["menu_item_id"], "name": item["name"], "swipeType": item["swipe_type"],
             "quantity": item["quantity"], "customization": item.get("customization") or ""}
            for item in items
        ],
    }
    if row.get("student_email"):
        result["studentEmail"] = row["student_email"]
    if row.get("scheduled_for"):
        result["scheduledFor"] = row["scheduled_for"]
    return result


def fetch_order(db: SyncPostgrestClient, value: str, column: str = "id") -> dict[str, Any] | None:
    rows = cast(list[dict[str, Any]], db.from_("orders").select(ORDER_COLUMNS).eq(column, value).execute().data)
    return order_json(rows[0]) if rows else None


@router.post("/orders", status_code=201)
def place_order(
    order: PlaceOrderRequest,
    user=Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
):
    """Save a reviewed meal as an order. Repeating the same idempotencyKey returns the same order."""
    db = user_client(access_token(credentials))
    # A retry acknowledges the saved order even if today's menu has changed or is offline.
    # This client uses the student's token, so RLS also applies to the key lookup.
    try:
        existing = fetch_order(db, str(order.idempotencyKey), "idempotency_key")
    except Exception as exc:
        raise HTTPException(503, "Could not check your order. Your cart is still here; please try again.") from exc
    if existing is not None:
        return existing

    problem = pickup_problem(order.scheduledFor)
    if problem:
        raise HTTPException(422, problem)

    review = review_cart(order)
    if not review["canSubmit"]:
        raise HTTPException(409, {"message": "Your meal needs review before ordering.", "issues": review["issues"]})

    params: Any = {
        "p_idempotency_key": str(order.idempotencyKey),
        "p_swipes": order.swipes,
        "p_scheduled_for": order.scheduledFor.isoformat() if order.scheduledFor else None,
        "p_items": [{
            "id": item.id,
            "quantity": item.quantity,
            "customization": customization_text(item.id, item.customizations),
        } for item in order.items],
    }
    try:
        order_id = db.rpc("place_scheduled_order", params).execute().data
        saved = fetch_order(db, str(order_id))
    except APIError as exc:
        if exc.code == BAD_PICKUP:
            # The time passed the check above but was too soon by the time the database saw it.
            message = PICKUP_MESSAGES.get(exc.details or "", PICKUP_MESSAGES["pickup_too_soon"])
            raise HTTPException(422, message) from exc
        if exc.code == INVALID_ORDER:
            raise HTTPException(409, {
                "message": "The menu changed while you were ordering. Look over your order and try again.",
                "issues": [],
            }) from exc
        if exc.code == TOO_MANY_ORDERS:
            # The database passes which limit was hit as the error detail.
            message = ORDER_LIMIT_MESSAGES.get(exc.details or "", ORDER_LIMIT_MESSAGES["open_orders"])
            raise HTTPException(429, message) from exc
        raise HTTPException(503, "Could not save your order. Your cart is still here; please try again.") from exc
    except Exception as exc:
        # Do not leak database details or credentials to the browser.
        raise HTTPException(503, "Could not save your order. Your cart is still here; please try again.") from exc
    if saved is None:
        raise HTTPException(503, "Could not save your order. Your cart is still here; please try again.")
    return saved


def history_cursor(before: datetime, before_id: UUID | None) -> str | None:
    """The PostgREST `or` filter for "older than this order", or None for a time-only cutoff.

    Orders are sorted by (created_at, id), newest first, so the next page is everything
    placed earlier, plus anything placed at the same instant with a smaller id. Without the
    id, two orders saved in the same microsecond could fall between two pages and be skipped."""
    if before_id is None:
        return None
    if before.tzinfo is None:
        before = before.replace(tzinfo=timezone.utc)
    stamp = before.astimezone(timezone.utc).isoformat()
    # Quoted, because a timestamp contains PostgREST's reserved "." and ":".
    return f'created_at.lt."{stamp}",and(created_at.eq."{stamp}",id.lt.{before_id})'


@router.get("/orders")
def list_orders(
    user=Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    limit: Annotated[int, Query(ge=1, le=MAX_ORDER_PAGE)] = MAX_ORDER_PAGE,
    before: datetime | None = None,
    beforeId: UUID | None = None,  # noqa: N803 (camelCase like the rest of the API)
):
    """The signed-in student's orders, newest first, one page at a time (order history, US2).

    Row-level security hides everyone else's orders. A page is never longer than
    MAX_ORDER_PAGE, so one request can't pull a student's whole history at once. To get the
    next, older page, pass the createdAt and id of the last order you have as `before` and
    `beforeId`."""
    if beforeId is not None and before is None:
        raise HTTPException(422, "beforeId needs before.")
    db = user_client(access_token(credentials))
    try:
        query = db.from_("orders").select(ORDER_COLUMNS)
        if before is not None:
            cursor = history_cursor(before, beforeId)
            query = query.or_(cursor) if cursor else query.lt("created_at", before.isoformat())
        rows = cast(
            list[dict[str, Any]],
            query.order("created_at", desc=True).order("id", desc=True).limit(limit).execute().data,
        )
    except Exception as exc:
        raise HTTPException(503, "Could not load your orders. Please try again.") from exc
    return [order_json(row) for row in rows]


@router.get("/orders/{order_id}")
def read_order(
    order_id: UUID,
    user=Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
):
    """One of the signed-in student's orders. Someone else's order looks the same as a missing one."""
    db = user_client(access_token(credentials))
    try:
        saved = fetch_order(db, str(order_id))
    except Exception as exc:
        raise HTTPException(503, "Could not load this order. Please try again.") from exc
    if saved is None:
        raise HTTPException(404, "Order not found.")
    return saved


@router.post("/orders/{order_id}/cancel")
def cancel_order(
    order_id: UUID,
    user=Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
):
    """Cancel one of the signed-in student's orders while the kitchen hasn't started it (US23).

    The database function checks ownership and status in one update, so this route can't
    cancel someone else's order or race with a kitchen status change."""
    db = user_client(access_token(credentials))
    try:
        db.rpc("cancel_order", {"p_order_id": str(order_id)}).execute()
    except APIError as exc:
        if exc.code == "42501":
            raise HTTPException(401, "Sign in required.") from exc
        if exc.code == "P0002":
            raise HTTPException(404, "Order not found.") from exc
        if exc.code == WRONG_STATE:
            # The database passes the order's current status as the error detail.
            message = TOO_LATE_TO_CANCEL.get(exc.details or "", TOO_LATE_TO_CANCEL["Preparing"])
            raise HTTPException(409, message) from exc
        raise HTTPException(503, "Could not cancel this order. Please try again.") from exc
    except Exception as exc:
        raise HTTPException(503, "Could not cancel this order. Please try again.") from exc
    # The cancel has been saved. If reading the order back fails, still report it as cancelled.
    try:
        saved = fetch_order(db, str(order_id))
    except Exception:
        saved = None
    return saved or {"id": str(order_id), "status": "Cancelled"}


@router.patch("/orders/{order_id}")
def update_order_status(
    order_id: UUID,
    change: OrderStatusUpdate,
    user=Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
):
    """Move any order to a new status. Students cannot call this; the database checks again."""
    token = access_token(credentials)
    db = user_client(token)
    try:
        require_kitchen(token, str(user.id))
        db.rpc("set_order_status", {"p_order_id": str(order_id), "p_status": change.status}).execute()
        saved = fetch_order(db, str(order_id))
    except APIError as exc:
        if exc.code == "42501":
            raise HTTPException(403, "Kitchen access required.") from exc
        if exc.code == "P0002":
            raise HTTPException(404, "Order not found.") from exc
        if exc.code == "22023":
            raise HTTPException(422, "That status is not allowed.") from exc
        if exc.code == WRONG_STATE:
            raise HTTPException(409, "This order was cancelled by the student.") from exc
        raise HTTPException(503, "Could not update this order. Please try again.") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Could not update this order. Please try again.") from exc
    if saved is None:
        raise HTTPException(404, "Order not found.")
    return saved


@router.patch("/menu/{item_id}")
def update_item_availability(
    item_id: Annotated[str, Field(min_length=1, max_length=100)],
    change: AvailabilityUpdate,
    user=Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
):
    """Mark a menu item sold out or available. Students cannot call this."""
    token = access_token(credentials)
    db = user_client(token)
    try:
        require_kitchen(token, str(user.id))
        params: Any = {"p_id": item_id, "p_available": change.available}
        db.rpc("set_item_availability", params).execute()
    except APIError as exc:
        if exc.code == "42501":
            raise HTTPException(403, "Kitchen access required.") from exc
        if exc.code == "P0002":
            raise HTTPException(404, "Menu item not found.") from exc
        raise HTTPException(503, "Could not update this item. Please try again.") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Could not update this item. Please try again.") from exc
    return {"id": item_id, "available": change.available}


@router.post("/menu/{item_id}/restock")
def restock_item(
    item_id: Annotated[str, Field(min_length=1, max_length=100)],
    user=Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
):
    """Reset a menu item to the default stock. Students cannot call this (US-37)."""
    token = access_token(credentials)
    db = user_client(token)
    try:
        require_kitchen(token, str(user.id))
        db.rpc("restock_item", {"p_id": item_id}).execute()
    except APIError as exc:
        if exc.code == "42501":
            raise HTTPException(403, "Kitchen access required.") from exc
        if exc.code == "P0002":
            raise HTTPException(404, "Menu item not found.") from exc
        raise HTTPException(503, "Could not restock this item. Please try again.") from exc
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, "Could not restock this item. Please try again.") from exc
    return {"id": item_id, "available": True, "stockCount": DEFAULT_STOCK}
