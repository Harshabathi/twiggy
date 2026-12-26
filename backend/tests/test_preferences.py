"""Preference memory: what counts as history, and that it never widens what is safe."""
import pytest

from backend import models, services
from backend.tests.test_search import DISHES, auth, client, menu, search, sessions  # noqa: F401

DISH = "D0001"  # R001, Bengaluru, open
SECOND = "D0002"  # R001
NUT_DISH = "D0003"  # R001, contains tree_nut


def order(sessions, headers, *items):
    """Place one order of (dish_id, quantity) pairs the way the app does."""
    with sessions() as db:
        user = services.resolve_user_from_token(db, headers["Authorization"].split()[1])
        for dish_id, quantity in items:
            services.add_to_cart(db, user, dish_id, quantity)
        preview = services.preview_order(db, user)
        return services.place_order(db, user, preview.confirmation_id).order_id


def preferences(client, headers):
    res = client.get("/api/orders/preferences", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def test_requires_token(client):
    res = client.get("/api/orders/preferences")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "INVALID_TOKEN"


def test_new_user_has_no_history(client):
    assert preferences(client, auth(client)) == {
        "order_count": 0,
        "favourite_dishes": [],
        "favourite_cuisines": [],
        "last_order": None,
    }


def test_counts_orders_not_quantities(client, sessions):
    headers = auth(client)
    order(sessions, headers, (DISH, 1))
    order(sessions, headers, (SECOND, 3))
    last = order(sessions, headers, (DISH, 2))

    result = preferences(client, headers)

    assert result["order_count"] == 3
    favourites = [
        (p["dish"]["id"], p["times_ordered"], p["quantity"]) for p in result["favourite_dishes"]
    ]
    assert favourites == [(DISH, 2, 2), (SECOND, 1, 3)]
    assert result["last_order"]["order_id"] == last
    assert [(p["dish"]["id"], p["quantity"]) for p in result["last_order"]["items"]] == [(DISH, 2)]
    assert len(result["favourite_cuisines"]) == 1
    assert client.get(f"/api/orders/{last}", headers=headers).status_code == 200


def test_cancelled_orders_and_other_users_do_not_count(client, sessions):
    headers, other = auth(client), auth(client)
    cancelled = order(sessions, headers, (DISH, 1))
    assert client.post(f"/api/orders/{cancelled}/cancel", headers=headers).status_code == 200
    order(sessions, other, (SECOND, 1))

    assert preferences(client, headers)["order_count"] == 0
    assert [p["dish"]["id"] for p in preferences(client, other)["favourite_dishes"]] == [SECOND]


def test_past_dish_is_checked_against_the_current_profile(client, sessions):
    headers = auth(client)
    order(sessions, headers, (NUT_DISH, 1))
    res = client.put("/api/auth/profile", headers=headers, json={"allergens": ["tree_nut"]})
    assert res.status_code == 200, res.text

    past = preferences(client, headers)["favourite_dishes"][0]
    assert past["issues"] == ["ALLERGEN_VIOLATION"] and not past["dish"]["safe"]

    found = search(client, headers, limit=50)["restaurants"]
    assert NUT_DISH not in [d["id"] for r in found for d in r["matching_dishes"]]
    res = client.post("/api/cart/items", headers=headers, json={"dish_id": NUT_DISH})
    assert res.json()["error"]["code"] == "ALLERGEN_VIOLATION"


def test_closed_restaurant_is_reported(client, sessions):
    headers = auth(client)
    order(sessions, headers, (DISH, 1))

    def set_open(value):
        with sessions() as db:
            db.get(models.Restaurant, "R001").is_open = value
            db.commit()

    set_open(False)
    try:
        result = preferences(client, headers)
        assert result["favourite_dishes"][0]["issues"] == ["RESTAURANT_CLOSED"]
        assert result["last_order"]["items"][0]["issues"] == ["RESTAURANT_CLOSED"]
    finally:
        set_open(True)  # the database is shared by the module


def without_history(result):
    for restaurant in result["restaurants"]:
        for dish in restaurant["matching_dishes"]:
            dish["times_ordered"] = 0
    return result


def test_rating_order_puts_past_dishes_first(client, sessions):
    headers, fresh = auth(client), auth(client)
    target = search(client, fresh, limit=50)["restaurants"][-1]
    dish_id = target["matching_dishes"][-1]["id"]
    order(sessions, headers, (dish_id, 1))

    first = search(client, headers, limit=50)["restaurants"][0]

    assert first["id"] == target["id"]
    assert first["matching_dishes"][0]["id"] == dish_id
    assert first["matching_dishes"][0]["times_ordered"] == 1
    on_menu = {d["id"]: d["times_ordered"] for d in menu(client, headers, target["id"])["dishes"]}
    assert on_menu[dish_id] == 1 and sum(on_menu.values()) == 1


@pytest.mark.parametrize("sort", ["price", "eta"])
def test_other_sorts_ignore_history(client, sessions, sort):
    headers, fresh = auth(client), auth(client)
    order(sessions, headers, (DISH, 1))

    result = search(client, headers, sort=sort, limit=50)

    assert without_history(result) == search(client, fresh, sort=sort, limit=50)


def test_history_does_not_pass_filters(client, sessions):
    headers = auth(client, budget=1000)
    order(sessions, headers, (DISH, 1))
    price = next(d["price"] for d in DISHES if d["id"] == DISH)

    found = search(client, headers, max_price=price - 1, limit=50)["restaurants"]

    assert DISH not in [d["id"] for r in found for d in r["matching_dishes"]]


def group_order(sessions, host, friend, host_items, friend_items):
    """Place a group order at R001 from (dish_id, quantity) pairs."""
    with sessions() as db:
        users = [
            services.resolve_user_from_token(db, h["Authorization"].split()[1])
            for h in (host, friend)
        ]
        group = services.create_group_order(db, users[0], "R001")
        services.join_group_order(db, users[1], group.code)
        for user, items in zip(users, (host_items, friend_items)):
            for dish_id, quantity in items:
                services.set_group_item(db, user, group.group_id, dish_id, quantity)
        preview = services.preview_group_order(db, users[0], group.group_id)
        services.place_group_order(db, users[0], group.group_id, preview.confirmation_id)


def test_group_order_counts_only_the_hosts_own_dishes(client, sessions):
    host, friend = auth(client), auth(client)
    group_order(sessions, host, friend, [(DISH, 1)], [(DISH, 2), (SECOND, 1)])

    result = preferences(client, host)

    assert result["order_count"] == 1
    assert [(p["dish"]["id"], p["quantity"]) for p in result["favourite_dishes"]] == [(DISH, 1)]
    assert [p["dish"]["id"] for p in result["last_order"]["items"]] == [DISH]
    assert preferences(client, friend)["order_count"] == 0


def test_group_order_with_nothing_of_the_hosts_is_not_history(client, sessions):
    host, friend = auth(client), auth(client)
    group_order(sessions, host, friend, [], [(SECOND, 1)])
    assert preferences(client, host)["order_count"] == 0
