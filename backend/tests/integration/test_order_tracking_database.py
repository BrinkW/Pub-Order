"""Integration tests for order confirmation (US4) and pickup tracking (US6).

These go through the real API and real auth into the throwaway local Supabase that CI starts,
with no mocks in between. A status change is written straight to the database with the
service-role client, the way staff updates (US5) will store it, and the student's reads must
then return the stored status. Like the other integration tests, they only run against a
local database.
"""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

import pytest
from postgrest.exceptions import APIError
from supabase import create_client

# Shared helpers and settings from the US3 order integration tests.
from test_orders_database import (
    IS_LOCAL,
    MEAL_ITEM_IDS,
    SERVICE_KEY,
    SETTINGS,
    TEST_EMAIL,
    TEST_PASSWORD,
    place,
    sign_in,
)

from app import queue
from app.orders import user_client

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not (IS_LOCAL and TEST_EMAIL and TEST_PASSWORD and SERVICE_KEY),
        reason="Local Supabase is not running (start it with `supabase start`; see README)",
    ),
]


@pytest.fixture(scope="module")
def admin():
    """A service-role client, used only to set up and inspect database state."""
    return create_client(SETTINGS.supabase_url, SERVICE_KEY)


@pytest.fixture(scope="module")
def student():
    return sign_in(TEST_EMAIL, TEST_PASSWORD)


@pytest.fixture(autouse=True)
def reset_meal_stock(admin):
    admin.table("menu_items").update({"stock_count": 10}).in_("id", MEAL_ITEM_IDS).execute()
    yield
    admin.table("menu_items").update({"stock_count": 10}).in_("id", MEAL_ITEM_IDS).execute()


@pytest.fixture(scope="module")
def other_student(admin):
    email, password = f"tracking-test-{uuid4().hex[:8]}@vanderbilt.edu", f"pw-{uuid4().hex}"
    user = admin.auth.admin.create_user({"email": email, "password": password, "email_confirm": True}).user
    yield sign_in(email, password)
    admin.auth.admin.delete_user(user.id)


@pytest.fixture
def order(client, admin, student):
    """A freshly placed order for the test student, deleted afterwards."""
    response = place(client, student[0])
    assert response.status_code == 201
    saved = response.json()
    yield saved
    admin.table("orders").delete().eq("id", saved["id"]).execute()


def headers(token):
    return {"Authorization": f"Bearer {token}"}


def stored_status(admin, order_id):
    return admin.table("orders").select("status").eq("id", order_id).execute().data[0]["status"]


def active_queue_size(admin):
    rows = admin.table("orders").select("id").in_("status", ["Received", "Preparing"]).execute().data
    return len(rows)


def test_public_queue_estimate_counts_only_orders_still_waiting(client, admin, order):
    """US-34: the public result is aggregate-only and stops counting an order once it is Ready."""
    waiting = active_queue_size(admin)

    response = client.get("/queue")

    assert response.status_code == 200
    assert response.json() == {"ordersInQueue": waiting, "estimatedWaitMinutes": waiting * 5}

    admin.table("orders").update({"status": "Ready"}).eq("id", order["id"]).execute()
    queue._clear_queue_cache()  # Simulate the five-second TTL ending before reading the update.
    ready = client.get("/queue")
    assert ready.json() == {"ordersInQueue": waiting - 1, "estimatedWaitMinutes": (waiting - 1) * 5}


def test_confirmation_reads_back_the_saved_order(client, student, order):
    """US4: refreshing the confirmation page re-reads exactly the order that was saved."""
    response = client.get(f"/orders/{order['id']}", headers=headers(student[0]))

    assert response.status_code == 200
    confirmation = response.json()
    assert confirmation == order
    assert confirmation["status"] == "Received"
    assert [item["name"] for item in confirmation["items"]] == ["Pub Burger", "Straight Cut Fries", "Sweet Tea"]


@pytest.mark.parametrize("status", ["Preparing", "Ready", "Collected"])
def test_student_sees_the_latest_stored_status(client, admin, student, order, status):
    """US6: after the status changes in the database, the order page and list both show it."""
    admin.table("orders").update({"status": status}).eq("id", order["id"]).execute()

    one = client.get(f"/orders/{order['id']}", headers=headers(student[0])).json()
    listed = {row["id"]: row for row in client.get("/orders", headers=headers(student[0])).json()}

    assert one["status"] == status
    assert listed[order["id"]]["status"] == status


def test_another_student_cannot_track_the_order(client, admin, other_student, order):
    """US4/US6 failure path: changing the id in the URL does not reveal someone else's order."""
    admin.table("orders").update({"status": "Ready"}).eq("id", order["id"]).execute()

    response = client.get(f"/orders/{order['id']}", headers=headers(other_student[0]))

    assert response.status_code == 404
    assert response.json() == {"detail": "Order not found."}


def test_student_cannot_change_their_own_order_status(admin, student, order):
    """US6 failure path: only staff may move an order along; the student's token is refused."""
    with pytest.raises(APIError):
        user_client(student[0]).from_("orders").update({"status": "Collected"}).eq("id", order["id"]).execute()

    assert stored_status(admin, order["id"]) == "Received"


def test_database_rejects_an_unknown_status(admin, order):
    """US6: the tracker only ever has to draw the known statuses."""
    with pytest.raises(APIError):
        admin.table("orders").update({"status": "Lost"}).eq("id", order["id"]).execute()

    assert stored_status(admin, order["id"]) == "Received"


def test_guest_cannot_track_an_order(client, order):
    assert client.get(f"/orders/{order['id']}").status_code == 401
    assert client.get("/orders").status_code == 401


def test_student_cancels_a_received_order(client, admin, student, order):
    """US23: cancelling stores Cancelled; repeating the request is harmless."""
    url = f"/orders/{order['id']}/cancel"

    first = client.post(url, headers=headers(student[0]))
    again = client.post(url, headers=headers(student[0]))

    assert first.status_code == 200
    assert first.json()["status"] == "Cancelled"
    assert again.status_code == 200
    assert stored_status(admin, order["id"]) == "Cancelled"


def test_another_student_cannot_cancel_the_order(client, admin, other_student, order):
    """US23 failure path: changing the id in the URL cannot cancel someone else's order."""
    response = client.post(f"/orders/{order['id']}/cancel", headers=headers(other_student[0]))

    assert response.status_code == 404
    assert stored_status(admin, order["id"]) == "Received"


def test_cancel_is_refused_once_the_kitchen_starts(client, admin, student, order):
    """US23 failure path: an order the kitchen is preparing stays in the queue."""
    admin.table("orders").update({"status": "Preparing"}).eq("id", order["id"]).execute()

    response = client.post(f"/orders/{order['id']}/cancel", headers=headers(student[0]))

    assert response.status_code == 409
    assert stored_status(admin, order["id"]) == "Preparing"


def test_history_lists_only_the_owners_orders(client, admin, student, other_student, order):
    """US2: another student's history never includes this order, and the owner's does."""
    mine = client.get("/orders", headers=headers(student[0])).json()
    theirs = client.get("/orders", headers=headers(other_student[0])).json()

    assert order["id"] in [row["id"] for row in mine]
    assert order["id"] not in [row["id"] for row in theirs]


def test_history_pages_back_in_time(client, student, order):
    """US2: the next page starts strictly before the oldest order on the current page."""
    first = client.get("/orders", params={"limit": 1}, headers=headers(student[0])).json()
    assert [row["id"] for row in first] == [order["id"]]

    older = client.get(
        "/orders", params={"limit": 100, "before": order["createdAt"], "beforeId": order["id"]},
        headers=headers(student[0]),
    ).json()

    newest_shown = datetime.fromisoformat(order["createdAt"])
    assert order["id"] not in [row["id"] for row in older]
    assert all(datetime.fromisoformat(row["createdAt"]) <= newest_shown for row in older)


def test_history_paging_keeps_orders_placed_at_the_same_instant(client, admin, student, order):
    """US2 review: two orders with the same created_at both appear, one page each, through
    the real PostgREST filter (this also checks the quoted timestamp syntax)."""
    second = place(client, student[0]).json()
    try:
        admin.table("orders").update({"created_at": order["createdAt"]}).eq("id", second["id"]).execute()
        pair = sorted([order["id"], second["id"]], reverse=True)

        first = client.get("/orders", params={"limit": 1}, headers=headers(student[0])).json()
        cursor = {"before": first[0]["createdAt"], "beforeId": first[0]["id"]}
        next_page = client.get("/orders", params={"limit": 1, **cursor}, headers=headers(student[0])).json()

        assert [first[0]["id"], next_page[0]["id"]] == pair
    finally:
        admin.table("orders").delete().eq("id", second["id"]).execute()
