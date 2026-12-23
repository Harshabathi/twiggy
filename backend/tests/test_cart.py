from contextlib import contextmanager
from datetime import timedelta

import pytest
from sqlalchemy import select

from backend import models, services
from backend.tests.test_search import (  # noqa: F401 (fixtures)
    DISHES,
    RESTAURANTS,
    auth,
    client,
    menu,
    search,
    sessions,
)

DISH = {d["id"]: d for d in DISHES}
CLOSED_DISH = next(d["id"] for d in DISHES if d["restaurant_id"] == "R013")
OTHER_DISH = next(  # open Bengaluru restaurant other than R001
    d["id"]
    for d in DISHES
    if d["restaurant_id"] != "R001"
    and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
    and RESTAURANTS[d["restaurant_id"]]["is_open"]
)


def add(client, headers, dish_id="D0001", **body):
    return client.post("/api/cart/items", headers=headers, json={"dish_id": dish_id, **body})


def set_qty(client, headers, quantity, dish_id="D0001"):
    return client.put(f"/api/cart/items/{dish_id}", headers=headers, json={"quantity": quantity})


def cart(client, headers):
    return client.get("/api/cart", headers=headers).json()


def preview(client, headers, **body):
    return client.post("/api/cart/preview", headers=headers, json=body)


def place(client, headers, confirmation_id, **body):
    return client.post(
        "/api/orders", headers=headers, json={"confirmation_id": confirmation_id, **body}
    )


def ready(client, headers, **body):
    """Add a dish and preview it; returns the confirmation id."""
    assert add(client, headers, **body).status_code == 200
    return preview(client, headers).json()["confirmation_id"]


def code(res):
    assert res.status_code >= 400, res.text
    return res.json()["error"]["code"]


def set_profile(client, headers, **changes):
    assert client.put("/api/auth/profile", headers=headers, json=changes).status_code == 200


def order_count(sessions):
    with sessions() as db:
        return len(db.scalars(select(models.Order.id)).all())


@contextmanager
def changed(sessions, model, key, **values):
    """Temporarily edit a catalog row; the database is shared by the module."""
    with sessions() as db:
        row = db.get(model, key)
        old = {name: getattr(row, name) for name in values}
        for name, value in values.items():
            setattr(row, name, value)
        db.commit()
    try:
        yield
    finally:
        with sessions() as db:
            row = db.get(model, key)
            for name, value in old.items():
                setattr(row, name, value)
            db.commit()


@pytest.mark.parametrize(
    "method, path",
    [
        ("get", "/api/cart"),
        ("post", "/api/cart/items"),
        ("put", "/api/cart/items/D0001"),
        ("delete", "/api/cart"),
        ("post", "/api/cart/preview"),
        ("post", "/api/orders"),
    ],
)
def test_requires_token(client, method, path):
    body = {"dish_id": "D0001", "quantity": 1, "confirmation_id": "x"}
    kwargs = {} if method in ("get", "delete") else {"json": body}
    res = getattr(client, method)(path, **kwargs)
    assert res.status_code == 401
    assert code(res) == "INVALID_TOKEN"


def test_user_id_in_body_is_ignored(client):
    first, second = auth(client), auth(client)
    other_id = client.get("/api/auth/me", headers=second).json()["id"]
    assert add(client, first, user_id=other_id).status_code == 200
    assert cart(client, second)["items"] == []
    assert len(cart(client, first)["items"]) == 1


def test_add_and_add_again(client):
    headers = auth(client)
    first = add(client, headers).json()
    assert first["total"] == 343 and first["restaurant_id"] == "R001"
    again = add(client, headers).json()
    assert again["items"][0]["quantity"] == 2 and again["total"] == 686
    assert again["issues"] == []


@pytest.mark.parametrize(
    "diet, allergens, dish_id, expected",
    [
        ("nonveg", ["tree_nut"], "D0003", "ALLERGEN_VIOLATION"),
        ("veg", [], "D0002", "DIET_VIOLATION"),
        ("nonveg", [], CLOSED_DISH, "RESTAURANT_CLOSED"),
    ],
)
def test_unsafe_dish_is_rejected(client, diet, allergens, dish_id, expected):
    headers = auth(client, diet, allergens)
    res = add(client, headers, dish_id)
    assert code(res) == expected
    assert cart(client, headers)["items"] == []


def test_unknown_dish(client):
    res = add(client, auth(client), "D9999")
    assert res.status_code == 404 and code(res) == "DISH_NOT_FOUND"


def test_cross_city_is_rejected(client):
    res = add(client, auth(client, city="Mumbai"))
    assert res.status_code == 422 and code(res) == "OUT_OF_DELIVERY_AREA"
    assert add(client, auth(client, city="bangalore")).status_code == 200


@pytest.mark.parametrize(
    "changes, dish_id, expected",
    [
        ({"allergens": ["tree_nut"]}, "D0003", "ALLERGEN_VIOLATION"),
        ({"diet": "veg"}, "D0002", "DIET_VIOLATION"),
        ({"city": "Mumbai"}, "D0001", "OUT_OF_DELIVERY_AREA"),
    ],
)
def test_profile_change_after_add(client, sessions, changes, dish_id, expected):
    headers = auth(client)
    confirmation_id = ready(client, headers, dish_id=dish_id)
    set_profile(client, headers, **changes)
    assert cart(client, headers)["issues"] == [expected]
    before = order_count(sessions)
    assert code(preview(client, headers)) == expected
    assert code(place(client, headers, confirmation_id)) == expected
    assert code(set_qty(client, headers, 3, dish_id)) == expected
    assert order_count(sessions) == before
    assert set_qty(client, headers, 0, dish_id).json()["items"] == []  # never blocked


def test_restaurant_closes_after_preview(client, sessions):
    headers = auth(client)
    confirmation_id = ready(client, headers)
    before = order_count(sessions)
    with changed(sessions, models.Restaurant, "R001", is_open=False):
        assert cart(client, headers)["issues"] == ["RESTAURANT_CLOSED"]
        assert code(place(client, headers, confirmation_id)) == "RESTAURANT_CLOSED"
    assert order_count(sessions) == before


def test_cross_restaurant(client):
    headers = auth(client, budget=5000)
    add(client, headers)
    res = add(client, headers, OTHER_DISH)
    assert res.status_code == 409 and code(res) == "CROSS_RESTAURANT_CONFLICT"
    replaced = add(client, headers, OTHER_DISH, replace_cart=True).json()
    assert [i["dish_id"] for i in replaced["items"]] == [OTHER_DISH]
    assert replaced["restaurant_id"] == DISH[OTHER_DISH]["restaurant_id"]


def test_rejected_replace_keeps_old_cart(client):
    headers = auth(client)
    add(client, headers)
    assert code(add(client, headers, CLOSED_DISH, replace_cart=True)) == "RESTAURANT_CLOSED"
    assert [i["dish_id"] for i in cart(client, headers)["items"]] == ["D0001"]


def test_quantities(client):
    headers = auth(client)
    for bad in (0, 51, -1):
        assert code(add(client, headers, quantity=bad)) == "VALIDATION_ERROR"
    add(client, headers, quantity=50)
    assert code(add(client, headers)) == "VALIDATION_ERROR"
    assert set_qty(client, headers, 2).json()["total"] == 686
    assert code(set_qty(client, headers, 51)) == "VALIDATION_ERROR"
    assert code(set_qty(client, headers, 1, "D0003")) == "VALIDATION_ERROR"  # not in cart
    emptied = set_qty(client, headers, 0).json()
    assert emptied["items"] == [] and emptied["restaurant_id"] is None


def test_clear_cart(client):
    headers = auth(client)
    add(client, headers)
    assert client.delete("/api/cart", headers=headers).json()["total"] == 0
    assert add(client, headers, OTHER_DISH).status_code == 200


def test_preview(client):
    headers = auth(client, budget=100)
    assert code(preview(client, headers)) == "VALIDATION_ERROR"  # empty cart
    add(client, headers)
    assert code(preview(client, headers, max_total=300)) == "BUDGET_EXCEEDED"
    assert code(preview(client, headers, max_total=0)) == "VALIDATION_ERROR"
    result = client.post("/api/cart/preview", headers=headers).json()  # no body
    assert result["total"] == 343 and result["confirmation_id"]
    assert result["eta_min"] >= DISH["D0001"]["prep_minutes"]
    assert result["requires_reconfirmation"] is False


def test_successful_order(client, sessions):
    headers = auth(client)
    confirmation_id = ready(client, headers, quantity=2)
    order = place(client, headers, confirmation_id).json()
    assert order["status"] == "PLACED" and order["total"] == 686
    assert order["items"][0]["quantity"] == 2
    assert cart(client, headers)["items"] == []
    user_id = client.get("/api/auth/me", headers=headers).json()["id"]
    with sessions() as db:
        assert db.get(models.Order, order["order_id"]).user_id == user_id
    # used once only, even with an identical cart
    add(client, headers, quantity=2)
    assert code(place(client, headers, confirmation_id)) == "INVALID_CONFIRMATION_ID"


def test_bad_confirmation_ids(client, sessions):
    owner, other = auth(client), auth(client)
    confirmation_id = ready(client, owner)
    add(client, other)
    before = order_count(sessions)
    for headers, value in ((owner, "made-up"), (other, confirmation_id)):
        res = place(client, headers, value)
        assert res.status_code == 400 and code(res) == "INVALID_CONFIRMATION_ID"
    preview(client, owner)  # supersedes the first id
    assert code(place(client, owner, confirmation_id)) == "INVALID_CONFIRMATION_ID"
    assert order_count(sessions) == before


def test_expired_confirmation(client, sessions):
    headers = auth(client)
    confirmation_id = ready(client, headers)
    with sessions() as db:
        row = db.get(models.Confirmation, confirmation_id)
        row.expires_at = services._now() - timedelta(seconds=1)
        db.commit()
    assert code(place(client, headers, confirmation_id)) == "INVALID_CONFIRMATION_ID"


def test_cart_change_and_restore(client):
    headers = auth(client)
    confirmation_id = ready(client, headers)
    set_qty(client, headers, 2)
    assert code(place(client, headers, confirmation_id)) == "INVALID_CONFIRMATION_ID"
    set_qty(client, headers, 1)
    assert place(client, headers, confirmation_id).status_code == 200


def test_emptied_cart_cannot_be_placed(client):
    headers = auth(client)
    confirmation_id = ready(client, headers)
    client.delete("/api/cart", headers=headers)
    assert code(place(client, headers, confirmation_id)) == "INVALID_CONFIRMATION_ID"


@pytest.mark.parametrize("changes", [{"address": "1 New Road"}, {"lat": 12.99}])
def test_delivery_change_cancels_confirmation(client, changes):
    headers = auth(client)
    confirmation_id = ready(client, headers)
    set_profile(client, headers, **changes)
    assert code(place(client, headers, confirmation_id)) == "INVALID_CONFIRMATION_ID"


def test_price_change_cancels_confirmation(client, sessions):
    headers = auth(client)
    confirmation_id = ready(client, headers)
    with changed(sessions, models.Dish, "D0001", price=999):
        assert code(place(client, headers, confirmation_id)) == "INVALID_CONFIRMATION_ID"


def test_high_value_needs_a_second_call(client, sessions):
    headers = auth(client)
    add(client, headers, quantity=6)
    result = preview(client, headers).json()
    assert result["total"] == 2058 and result["requires_reconfirmation"] is True
    confirmation_id = result["confirmation_id"]
    before = order_count(sessions)

    first = place(client, headers, confirmation_id, high_value_confirmed=True)
    assert first.status_code == 409 and code(first) == "HIGH_VALUE_RECONFIRM_REQUIRED"
    assert code(place(client, headers, confirmation_id)) == "HIGH_VALUE_RECONFIRM_REQUIRED"
    assert order_count(sessions) == before

    done = place(client, headers, confirmation_id, high_value_confirmed=True)
    assert done.status_code == 200 and done.json()["status"] == "PLACED"


def test_matched_by(client):
    restaurant = next(
        r for r in RESTAURANTS.values() if "dosa" in r["name"].lower() and r["is_open"]
    )
    headers = auth(client, city=restaurant["city"], budget=5000)
    result = search(client, headers, query="dosa", limit=50)
    seen = set()
    restaurant_only = []  # per restaurant, in result order
    for r in result["restaurants"]:
        kinds = [d["matched_by"] for d in r["matching_dishes"]]
        for d in r["matching_dishes"]:
            expected = "dish_name" if "dosa" in d["name"].lower() else "restaurant_name"
            assert d["matched_by"] == expected
        assert kinds == sorted(kinds)  # dish_name first
        restaurant_only.append(set(kinds) == {"restaurant_name"})
        seen.update(kinds)
    assert seen == {"dish_name", "restaurant_name"}
    assert restaurant_only == sorted(restaurant_only)

    plain = search(client, headers)
    assert all(d["matched_by"] is None for r in plain["restaurants"] for d in r["matching_dishes"])
    assert all(d["matched_by"] is None for d in menu(client, headers, "R001")["dishes"])


def test_add_does_not_overwrite_a_parallel_add(client, sessions):
    headers = auth(client)
    user_id = client.get("/api/auth/me", headers=headers).json()["id"]
    with sessions() as first, sessions() as second:
        user = first.get(models.User, user_id)
        services.add_to_cart(first, user, "D0001")  # leaves quantity 1 loaded in `first`
        services.add_to_cart(second, second.get(models.User, user_id), "D0001")
        assert services.add_to_cart(first, user, "D0001").items[0].quantity == 3
