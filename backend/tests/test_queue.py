from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import queue


@pytest.fixture(autouse=True)
def clear_queue_cache():
    queue._clear_queue_cache()
    yield
    queue._clear_queue_cache()


class QueueDatabase:
    def __init__(self, data=None, error=None):
        self.data = data
        self.error = error
        self.rpc_calls = []

    def rpc(self, name, params):
        self.rpc_calls.append((name, params))
        return self

    def execute(self):
        if self.error:
            raise self.error
        return SimpleNamespace(data=self.data)


def test_anyone_can_read_the_queue_and_wait_estimate(client, monkeypatch):
    database = QueueDatabase([{"orders_in_queue": 3, "estimated_wait_minutes": 15}])
    monkeypatch.setattr(queue, "get_supabase", lambda: database)

    response = client.get("/queue")

    assert response.status_code == 200
    assert response.json() == {"ordersInQueue": 3, "estimatedWaitMinutes": 15}
    assert response.headers["cache-control"] == "no-store"
    assert database.rpc_calls == [("queue_snapshot", {})]


def test_an_empty_queue_has_no_wait(client, monkeypatch):
    database = QueueDatabase([{"orders_in_queue": 0, "estimated_wait_minutes": 0}])
    monkeypatch.setattr(queue, "get_supabase", lambda: database)

    response = client.get("/queue")

    assert response.status_code == 200
    assert response.json() == {"ordersInQueue": 0, "estimatedWaitMinutes": 0}


def test_the_snapshot_is_cached_for_five_seconds(client, monkeypatch):
    database = QueueDatabase([{"orders_in_queue": 3, "estimated_wait_minutes": 15}])
    now = 100.0
    monkeypatch.setattr(queue, "get_supabase", lambda: database)
    monkeypatch.setattr(queue, "monotonic", lambda: now)

    first = client.get("/queue")
    second = client.get("/queue")

    assert first.json() == second.json()
    assert database.rpc_calls == [("queue_snapshot", {})]

    now = 105.1
    assert client.get("/queue").status_code == 200
    assert database.rpc_calls == [("queue_snapshot", {}), ("queue_snapshot", {})]


@pytest.mark.parametrize("data", [[], [{}], None])
def test_an_invalid_snapshot_is_temporarily_unavailable(client, monkeypatch, data):
    monkeypatch.setattr(queue, "get_supabase", lambda: QueueDatabase(data))

    response = client.get("/queue")

    assert response.status_code == 503
    assert response.json() == {"detail": "The queue estimate is temporarily unavailable."}


def test_a_database_failure_is_temporarily_unavailable(client, monkeypatch):
    monkeypatch.setattr(queue, "get_supabase", lambda: QueueDatabase(error=RuntimeError("offline")))

    with pytest.raises(HTTPException) as error:
        queue.load_queue()

    assert error.value.status_code == 503
    assert "temporarily unavailable" in error.value.detail
