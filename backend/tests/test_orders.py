from datetime import timedelta

import pytest
from pydantic import ValidationError

from backend import models, services
from backend.config import Settings
from backend.tests.test_cart import code, place, ready
from backend.tests.test_search import auth, client, sessions  # noqa: F401 (fixtures)

AGES = [(1, "ACCEPTED"), (2, "PREPARING"), (3, "OUT_FOR_DELIVERY"), (4, "DELIVERED")]


def order(client, headers, **body):
    return place(client, headers, ready(client, headers, **body)).json()["order_id"]


def track(client, headers, order_id="latest"):
    return client.get(f"/api/orders/{order_id}", headers=headers)


def cancel(client, headers, order_id):
    return client.post(f"/api/orders/{order_id}/cancel", headers=headers)


def age(sessions, order_id, steps):
    """Move the order back in time, just past `steps` lifecycle steps."""
    seconds = steps * services.settings.order_step_seconds + 1
    with sessions() as db:
        db.get(models.Order, order_id).created_at = services._now() - timedelta(seconds=seconds)
        db.commit()


def stored(sessions, order_id):
    with sessions() as db:
        return db.get(models.Order, order_id).status


def test_new_order(client):
    headers = auth(client)
    order_id = order(client, headers)
    result = track(client, headers, order_id).json()
    assert result["order_id"] == order_id and result["status"] == "PLACED"
    assert result["cancellable"] is True and result["next_status"] == "ACCEPTED"
    assert 0 < result["next_status_in_seconds"] <= services.settings.order_step_seconds


@pytest.mark.parametrize("steps,status", AGES)
def test_status_follows_age(client, sessions, steps, status):
    headers = auth(client)
    order_id = order(client, headers)
    age(sessions, order_id, steps)
    result = track(client, headers, order_id).json()
    assert result["status"] == status == stored(sessions, order_id)
    assert result["cancellable"] is (status == "ACCEPTED")


def test_delivered_has_no_next_status(client, sessions):
    headers = auth(client)
    order_id = order(client, headers)
    age(sessions, order_id, 40)
    result = track(client, headers, order_id).json()
    assert result["status"] == "DELIVERED"
    assert result["next_status"] is None and result["next_status_in_seconds"] is None


def test_status_never_goes_backwards(client, sessions, monkeypatch):
    headers = auth(client)
    order_id = order(client, headers)
    age(sessions, order_id, 2)
    assert track(client, headers, order_id).json()["status"] == "PREPARING"
    monkeypatch.setattr(services.settings, "order_step_seconds", 3600)
    result = track(client, headers, order_id).json()
    assert result["status"] == "PREPARING" == stored(sessions, order_id)
    assert result["next_status_in_seconds"] > 0


@pytest.mark.parametrize("steps", [0, 1])
def test_cancel(client, sessions, steps):
    headers = auth(client)
    order_id = order(client, headers)
    age(sessions, order_id, steps)
    result = cancel(client, headers, order_id).json()
    assert result["status"] == "CANCELLED" and result["cancellable"] is False
    assert result["next_status"] is None
    age(sessions, order_id, 4)
    assert track(client, headers, order_id).json()["status"] == "CANCELLED"
    assert stored(sessions, order_id) == "CANCELLED"


@pytest.mark.parametrize("steps", [2, 3, 4])
def test_too_late_to_cancel(client, sessions, steps):
    """The stored status is still PLACED: the age alone must block the cancel."""
    headers = auth(client)
    order_id = order(client, headers)
    age(sessions, order_id, steps)
    res = cancel(client, headers, order_id)
    assert res.status_code == 409 and code(res) == "NOT_CANCELLABLE"
    assert stored(sessions, order_id) != "CANCELLED"


def test_cancel_twice(client):
    headers = auth(client)
    order_id = order(client, headers)
    assert cancel(client, headers, order_id).status_code == 200
    assert code(cancel(client, headers, order_id)) == "NOT_CANCELLABLE"


def test_latest_is_newest(client):
    headers = auth(client)
    first, second = order(client, headers), order(client, headers)
    assert first != second
    assert track(client, headers).json()["order_id"] == second


def test_other_users_order_is_not_found(client, sessions):
    owner, other = auth(client), auth(client)
    order_id = order(client, owner)
    for res in (track(client, other, order_id), cancel(client, other, order_id)):
        assert res.status_code == 404 and code(res) == "ORDER_NOT_FOUND"
    assert stored(sessions, order_id) == "PLACED"


@pytest.mark.parametrize("order_id", [999999, 0, 10**30, "latest"])
def test_unknown_order(client, order_id):
    res = track(client, auth(client), order_id)
    assert res.status_code == 404 and code(res) == "ORDER_NOT_FOUND"


@pytest.mark.parametrize(
    "method,path",
    [("get", "/api/orders/latest"), ("get", "/api/orders/1"), ("post", "/api/orders/1/cancel")],
)
def test_requires_token(client, method, path):
    res = getattr(client, method)(path)
    assert res.status_code == 401 and code(res) == "INVALID_TOKEN"


def test_step_must_be_positive():
    with pytest.raises(ValidationError):
        Settings(order_step_seconds=0)
