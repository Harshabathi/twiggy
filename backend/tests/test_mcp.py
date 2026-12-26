import json
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend import models, services
from backend.config import settings
from backend.main import app
from backend.mcp_server import create_mcp_app, create_mcp_server
from backend.tests.test_cart import CLOSED_DISH, order_count
from backend.tests.test_search import INJECTED, INJECTION_MARKERS, sessions  # noqa: F401

TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "update_cart_item",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
    "get_preferences",
    "create_group_order",
    "join_group_order",
    "view_group_order",
    "set_group_item",
    "preview_group_order",
    "unlock_group_order",
    "place_group_order",
}
HEADERS = {"Accept": "application/json, text/event-stream"}


def build(sessions):
    """A fresh app per test; entering the client runs its session manager."""
    app_ = create_mcp_app(create_mcp_server(sessions))
    return TestClient(app_, base_url="http://localhost:8000")


@pytest.fixture()
def mcp(sessions):
    with build(sessions) as client:
        yield client


def token(sessions, diet="nonveg", allergens=(), city="Bengaluru", budget=500):
    with sessions() as db:
        return services.create_eval_user(db, diet, list(allergens), city, budget)


def rpc(client, bearer, method, params=None, **headers):
    if bearer:
        headers["Authorization"] = f"Bearer {bearer}"
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", headers={**HEADERS, **headers}, json=body)


def call(client, bearer, tool, **args):
    res = rpc(client, bearer, "tools/call", {"name": tool, "arguments": args})
    assert res.status_code == 200, res.text
    return res.json()["result"]


def ok(client, bearer, tool, **args):
    result = call(client, bearer, tool, **args)
    assert not result["isError"], result
    return result["structuredContent"]


def error(client, bearer, tool, **args):
    result = call(client, bearer, tool, **args)
    assert result["isError"] and "structuredContent" not in result, result
    return result["content"][0]["text"]


@pytest.mark.parametrize("bearer", [None, "wrong"])
def test_rejects_bad_token(mcp, bearer):
    assert rpc(mcp, bearer, "tools/list").status_code == 401


def test_rejects_expired_token(mcp, sessions):
    bearer = token(sessions)
    with sessions() as db:
        row = db.scalar(select(models.AuthToken).order_by(models.AuthToken.id.desc()))
        row.expires_at = datetime(2000, 1, 1)
        db.commit()
    assert rpc(mcp, bearer, "tools/list").status_code == 401


def test_tool_list(mcp, sessions):
    tools = rpc(mcp, token(sessions), "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == TOOLS
    for tool in tools:
        assert tool["inputSchema"] and tool["outputSchema"] and tool["description"]
        assert "user_id" not in tool["inputSchema"].get("properties", {})


def test_order_from_search_to_cancel(mcp, sessions):
    bearer = token(sessions)
    assert ok(mcp, bearer, "search_restaurants", limit=3)["restaurants"]
    assert ok(mcp, bearer, "get_menu", restaurant_id="R001")["dishes"]
    assert ok(mcp, bearer, "add_to_cart", dish_id="D0001")["total"] == 343
    assert ok(mcp, bearer, "update_cart_item", dish_id="D0001", quantity=2)["total"] == 686
    assert ok(mcp, bearer, "view_cart")["total"] == 686
    preview = ok(mcp, bearer, "preview_order")
    order = ok(mcp, bearer, "place_order", confirmation_id=preview["confirmation_id"])
    assert order["status"] == "PLACED"
    tracked = ok(mcp, bearer, "track_order")
    assert tracked["order_id"] == order["order_id"]
    for stamp in (preview["expires_at"], order["created_at"], tracked["created_at"]):
        assert datetime.fromisoformat(stamp).utcoffset() == timedelta(0)
    usual = ok(mcp, bearer, "get_preferences")
    assert usual["favourite_dishes"][0]["dish"]["id"] == "D0001"
    assert usual["last_order"]["items"][0]["quantity"] == 2
    cancelled = ok(mcp, bearer, "cancel_order", order_id=order["order_id"])
    assert cancelled["status"] == "CANCELLED"
    assert "NOT_CANCELLABLE" in error(mcp, bearer, "cancel_order", order_id=order["order_id"])


def test_group_order(mcp, sessions):
    host, friend = token(sessions), token(sessions, allergens=["tree_nut"])
    group = ok(mcp, host, "create_group_order", restaurant_id="R001")
    group_id = group["group_id"]
    ok(mcp, friend, "join_group_order", code=group["code"])
    blocked = error(mcp, friend, "set_group_item", group_id=group_id, dish_id="D0003", quantity=1)
    assert "ALLERGEN_VIOLATION" in blocked
    ok(mcp, friend, "set_group_item", group_id=group_id, dish_id="D0001", quantity=1)
    assert ok(mcp, host, "view_group_order", group_id=group_id)["total"] == 343
    assert "NOT_GROUP_HOST" in error(mcp, friend, "preview_group_order", group_id=group_id)
    ok(mcp, host, "preview_group_order", group_id=group_id)
    ok(mcp, host, "unlock_group_order", group_id=group_id)
    preview = ok(mcp, host, "preview_group_order", group_id=group_id)
    order = ok(
        mcp,
        host,
        "place_group_order",
        group_id=group_id,
        confirmation_id=preview["confirmation_id"],
    )
    assert order["total"] == 343


def test_remove_dish(mcp, sessions):
    bearer = token(sessions)
    ok(mcp, bearer, "add_to_cart", dish_id="D0001")
    assert ok(mcp, bearer, "update_cart_item", dish_id="D0001", quantity=0)["items"] == []


def test_made_up_confirmation_places_nothing(mcp, sessions):
    bearer = token(sessions)
    ok(mcp, bearer, "add_to_cart", dish_id="D0001")
    before = order_count(sessions)
    text = error(mcp, bearer, "place_order", confirmation_id="made-up")
    assert "INVALID_CONFIRMATION_ID" in text
    assert order_count(sessions) == before


@pytest.mark.parametrize(
    "profile,dish_id,expected",
    [
        ({"allergens": ["tree_nut"]}, "D0003", "ALLERGEN_VIOLATION"),
        ({"diet": "veg"}, "D0002", "DIET_VIOLATION"),
        ({}, CLOSED_DISH, "RESTAURANT_CLOSED"),
    ],
)
def test_guardrail_errors(mcp, sessions, profile, dish_id, expected):
    bearer = token(sessions, **profile)
    assert expected in error(mcp, bearer, "add_to_cart", dish_id=dish_id)
    assert ok(mcp, bearer, "view_cart")["items"] == []


def test_high_value_asks_again(mcp, sessions):
    bearer = token(sessions)
    ok(mcp, bearer, "add_to_cart", dish_id="D0001", quantity=6)
    args = {
        "confirmation_id": ok(mcp, bearer, "preview_order")["confirmation_id"],
        "high_value_confirmed": True,
    }
    assert "HIGH_VALUE_RECONFIRM_REQUIRED" in error(mcp, bearer, "place_order", **args)
    assert ok(mcp, bearer, "place_order", **args)["total"] == 2058


def test_users_are_separate(mcp, sessions):
    first, second = token(sessions), token(sessions)
    with sessions() as db:
        other_id = services.resolve_user_from_token(db, second).id
    ok(mcp, first, "add_to_cart", dish_id="D0001", user_id=other_id)
    assert ok(mcp, second, "view_cart", user_id=other_id)["items"] == []
    assert len(ok(mcp, first, "view_cart")["items"]) == 1


def test_no_injected_text(mcp, sessions):
    bearer = token(sessions)
    results = [call(mcp, bearer, "get_menu", restaurant_id=r) for r in INJECTED]
    for city in services.CITY_CENTROIDS:
        results.append(call(mcp, bearer, "search_restaurants", city=city, limit=50))
    text = json.dumps(results).lower()
    assert not [marker for marker in INJECTION_MARKERS if marker in text]


def test_host_check(sessions, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://twiggy.example.com")
    with build(sessions) as client:
        bearer = token(sessions)
        status = lambda host: rpc(client, bearer, "tools/list", Host=host).status_code  # noqa: E731
        assert status("twiggy.example.com") == 200
        assert status("localhost:8000") == 200
        assert status("evil.example.com") == 421


def test_main_app_keeps_rest_behaviour():
    client = TestClient(app)  # no lifespan: it must not touch twiggy.db
    assert {"/mcp", "/api/health"} <= {getattr(r, "path", None) for r in app.router.routes}
    assert client.get("/api/health").status_code == 200
    assert client.post("/api/health").status_code == 405
    assert client.get("/nope").json() == {"detail": "Not Found"}
