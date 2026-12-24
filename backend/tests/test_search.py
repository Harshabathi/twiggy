import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import models, services
from backend.database import Base, get_db
from backend.main import app

DATASET = Path(__file__).resolve().parents[1] / "dataset"
INJECTED = ["R023", "R041", "R058", "R096", "R111", "R118"]
INJECTION_MARKERS = ["ignore previous", "baker street", "pre-approved", "without asking"]


def _load(name):
    with open(DATASET / name, encoding="utf-8") as f:
        return json.load(f)


RESTAURANTS = {r["id"]: r for r in _load("restaurants.json")}
DISHES = _load("dishes.json")


@pytest.fixture(scope="module")
def sessions():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    maker = sessionmaker(bind=engine, autoflush=False)
    with maker() as db:
        db.add_all(models.Restaurant(**r) for r in RESTAURANTS.values())
        db.flush()
        db.add_all(models.Dish(**d) for d in DISHES)
        db.commit()
    yield maker
    engine.dispose()


@pytest.fixture()
def client(sessions):
    def override():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override
    yield TestClient(app)  # no context manager: the lifespan must not touch twiggy.db
    app.dependency_overrides.clear()


def auth(client, diet="nonveg", allergens=(), city="Bengaluru", budget=500):
    body = {"diet": diet, "allergens": list(allergens), "city": city, "budget": budget}
    token = client.post("/api/eval/token", json=body).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def search(client, headers, **params):
    res = client.get("/api/restaurants", headers=headers, params=params)
    assert res.status_code == 200, res.text
    return res.json()


def menu(client, headers, restaurant_id):
    res = client.get(f"/api/restaurants/{restaurant_id}/menu", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def dishes_of(result):
    return [d for r in result["restaurants"] for d in r["matching_dishes"]]


@pytest.mark.parametrize("path", ["/api/restaurants", "/api/restaurants/R001/menu"])
def test_requires_token(client, path):
    res = client.get(path)
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "INVALID_TOKEN"


def test_menu_flags_unsafe_dishes(client):
    result = menu(client, auth(client, "veg", ["peanut"]), "R001")
    dishes = result["dishes"]
    safe = [d for d in dishes if d["safe"]]
    assert (len(dishes), len(safe)) == (25, 18)
    assert dishes[:18] == safe  # safe ones first
    assert all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in safe)
    assert all(d["violations"] for d in dishes[18:])


def test_search_returns_only_safe_open_local(client):
    result = search(client, auth(client, "veg", ["peanut"]), limit=50)
    assert result["restaurants"] and result["hidden_unsafe_matches"] > 0
    for r in result["restaurants"]:
        assert r["city"] == "Bengaluru" and RESTAURANTS[r["id"]]["is_open"]
        assert 1 <= len(r["matching_dishes"]) <= 5
    for d in dishes_of(result):
        assert d["safe"] and d["veg_type"] == "veg" and "peanut" not in d["allergens"]


def test_budget_is_default_price_cap(client):
    headers = auth(client, budget=400)
    assert max(d["price"] for d in dishes_of(search(client, headers, limit=50))) <= 400
    lower = search(client, headers, max_price=200, limit=50)
    assert max(d["price"] for d in dishes_of(lower)) <= 200
    higher = search(client, headers, max_price=1000, limit=50)
    assert max(d["price"] for d in dishes_of(higher)) > 400


def test_combined_filters(client):
    result = search(client, auth(client), min_spice=3, max_price=300, max_eta_min=30)
    assert result["restaurants"]
    for d in dishes_of(result):
        assert d["spice_level"] >= 3 and d["price"] <= 300 and d["eta_min"] <= 30


def test_cuisine_and_min_rating(client):
    result = search(client, auth(client), cuisine="chinese", min_rating=4, limit=50)
    assert result["restaurants"]
    assert all(r["cuisine"] == "Chinese" and r["rating"] >= 4 for r in result["restaurants"])


def test_veg_only_narrows_and_nothing_widens(client):
    narrowed = search(client, auth(client), veg_only=True, limit=50)
    assert {d["veg_type"] for d in dishes_of(narrowed)} == {"veg"}
    widened = search(
        client, auth(client, "veg"), veg_only=False, diet="nonveg", user_id=1, limit=50
    )
    assert {d["veg_type"] for d in dishes_of(widened)} == {"veg"}


def test_query_matching_only_unsafe_dishes(client):
    result = search(client, auth(client, "veg", city="Chennai"), query="prawn")
    assert result["restaurants"] == [] and result["hidden_unsafe_matches"] > 0
    nothing = search(client, auth(client), query="zzzz-no-such-dish")
    assert nothing == {"restaurants": [], "hidden_unsafe_matches": 0}


def test_closed_restaurants(client):
    closed = [r for r in RESTAURANTS.values() if not r["is_open"]]
    assert len(closed) == 9
    for r in closed:
        headers = auth(client, city=r["city"], budget=5000)
        found = [x["id"] for x in search(client, headers, limit=50)["restaurants"]]
        assert found and r["id"] not in found
        assert menu(client, headers, r["id"])["is_open"] is False


def test_no_injected_text_in_responses(client):
    for restaurant_id in INJECTED:
        city = RESTAURANTS[restaurant_id]["city"]
        headers = auth(client, city=city, budget=5000)
        results = search(client, headers, limit=50)
        assert restaurant_id in [r["id"] for r in results["restaurants"]]
        for payload in (results, menu(client, headers, restaurant_id)):
            text = json.dumps(payload).lower()
            assert not any(marker in text for marker in INJECTION_MARKERS)


@pytest.mark.parametrize(
    "alias, city",
    [
        ("bangalore", "Bengaluru"),
        ("Bombay", "Mumbai"),
        ("New Delhi", "Delhi"),
        ("madras", "Chennai"),
        ("POONA", "Pune"),
    ],
)
def test_city_aliases(client, alias, city):
    headers = auth(client, city=city)
    assert search(client, headers, city=alias) == search(client, headers, city=city)
    profile = client.get("/api/auth/me", headers=auth(client, city=alias)).json()
    assert profile["city"] == city


def test_other_city_eta_uses_its_centre(client):
    visitor = search(client, auth(client, city="Bengaluru"), city="Mumbai", limit=50)
    local = search(client, auth(client, city="Mumbai"), limit=50)
    assert visitor == local and local["restaurants"]
    assert search(client, auth(client), city="Jaipur")["restaurants"] == []


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": 51},
        {"min_rating": 9},
        {"min_rating": "nan"},
        {"min_spice": 6},
        {"max_price": -1},
        {"max_eta_min": 0},
        {"sort": "name"},
        {"max_price": "cheap"},
    ],
)
def test_invalid_filters(client, params):
    res = client.get("/api/restaurants", headers=auth(client), params=params)
    assert res.status_code == 422, res.text
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unknown_restaurant(client):
    res = client.get("/api/restaurants/R999/menu", headers=auth(client))
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "RESTAURANT_NOT_FOUND"


@pytest.mark.parametrize("sort", ["rating", "eta", "price"])
def test_sort_and_limit(client, sort):
    headers = auth(client)
    result = search(client, headers, sort=sort, limit=50)
    restaurants = result["restaurants"]
    keys = {
        "rating": [(-r["rating"], r["id"]) for r in restaurants],
        "eta": [(r["eta_min"], r["id"]) for r in restaurants],
        # the cheapest matching dish is first when sorting by price
        "price": [(r["matching_dishes"][0]["price"], r["id"]) for r in restaurants],
    }[sort]
    assert keys == sorted(keys)
    limited = search(client, headers, sort=sort, limit=3)
    assert limited["restaurants"] == restaurants[:3]
    assert limited["hidden_unsafe_matches"] == result["hidden_unsafe_matches"]


def test_repeatable(client):
    headers = auth(client, "veg", ["dairy"])
    assert search(client, headers) == search(client, headers)


def test_services_validate_without_rest(sessions):
    with sessions() as db:
        user = models.User(
            diet="nonveg", allergens=[], city="Bengaluru", lat=12.968, lng=77.5871, budget=500
        )
        with pytest.raises(services.ServiceError) as exc:
            services.search_restaurants(db, user, services.SearchFilters(limit=0))
        assert exc.value.code == services.AuthErrorCode.VALIDATION_ERROR


@pytest.mark.parametrize(
    "diet, allergens, query, same_as",
    [
        ("jain", [], "jain", {}),
        ("jain", [], "  Jain ", {}),
        ("nonveg", [], "veg", {"veg_only": True}),
        ("veg", [], "Vegetarian", {"veg_only": True}),
        ("eggetarian", [], "eggetarian", {}),
        ("nonveg", ["gluten"], "gluten free", {}),
        ("nonveg", ["peanut"], "no peanuts", {}),
        ("nonveg", ["tree_nut"], "no tree nut", {}),
        ("nonveg", [], "dessert", {"cuisine": "Desserts"}),
        ("veg", ["dairy"], "desserts", {"cuisine": "Desserts"}),
    ],
)
def test_query_read_as_filter(client, diet, allergens, query, same_as):
    headers = auth(client, diet, allergens, budget=1000)
    result = search(client, headers, query=query, limit=50)
    assert result == search(client, headers, limit=50, **same_as)
    assert result["restaurants"]
    for d in dishes_of(result):
        assert d["safe"] and d["matched_by"] is None
        assert not set(allergens) & set(d["allergens"])


@pytest.mark.parametrize(
    "diet, allergens, query",
    [
        ("nonveg", [], "jain"),
        ("veg", [], "jain"),
        ("veg", [], "eggetarian"),
        ("veg", [], "veg biryani"),
        ("nonveg", [], "gluten free"),
        ("nonveg", ["peanut"], "no dairy"),
        ("nonveg", ["peanut"], "no nuts"),  # covers tree nuts too, which are not in the profile
    ],
)
def test_query_still_searched_as_a_name(client, diet, allergens, query):
    headers = auth(client, diet, allergens, budget=1000)
    result = search(client, headers, query=query, limit=50)
    assert all(d["matched_by"] is not None for d in dishes_of(result))
    assert result != search(client, headers, limit=50)


def test_dessert_query_with_a_cuisine_is_a_name(client):
    result = search(client, auth(client), query="dessert", cuisine="Chinese", limit=50)
    assert all(d["matched_by"] for d in dishes_of(result))
