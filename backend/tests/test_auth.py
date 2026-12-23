import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend import services
from backend.config import settings
from backend.database import Base, get_db
from backend.main import app
from backend.models import AuthToken, User

EVAL_BODY = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
CREDS = {"email": "asha@example.com", "password": "s3cret-pass"}


@pytest.fixture()
def sessions():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(bind=engine, autoflush=False)
    engine.dispose()


@pytest.fixture()
def client(sessions):
    def override():
        with sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override
    yield TestClient(app)  # no context manager: the lifespan must not touch twiggy.db
    app.dependency_overrides.clear()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def eval_token(client, **changes):
    res = client.post("/api/eval/token", json={**EVAL_BODY, **changes})
    assert res.status_code == 200, res.text
    return res.json()["token"]


def me(client, token):
    res = client.get("/api/auth/me", headers=bearer(token))
    assert res.status_code == 200, res.text
    return res.json()


def error_code(res):
    return res.json()["error"]["code"]


def test_health(client):
    assert client.get("/api/health").status_code == 200


def test_eval_token_profile(client):
    token = eval_token(client)
    assert token
    user = me(client, token)
    assert (user["diet"], user["allergens"], user["city"], user["budget"]) == (
        "veg", ["peanut"], "Bengaluru", 500,
    )
    assert (user["lat"], user["lng"]) == services.CITY_CENTROIDS["Bengaluru"]
    assert user["is_eval"] is True


def test_eval_token_creates_distinct_users(client):
    first, second = eval_token(client), eval_token(client)
    assert first != second
    assert me(client, first)["id"] != me(client, second)["id"]


@pytest.mark.parametrize(
    "changes", [{"diet": "vegan"}, {"budget": 0}, {"budget": -5}, {"budget": 10**30}]
)
def test_eval_token_rejects_bad_values(client, changes):
    res = client.post("/api/eval/token", json={**EVAL_BODY, **changes})
    assert res.status_code == 422
    assert error_code(res) == "VALIDATION_ERROR"


@pytest.mark.parametrize("missing", ["diet", "allergens", "city", "budget"])
def test_eval_token_requires_all_fields(client, missing):
    body = {key: value for key, value in EVAL_BODY.items() if key != missing}
    res = client.post("/api/eval/token", json=body)
    assert res.status_code == 422
    assert error_code(res) == "VALIDATION_ERROR"


def test_allergen_normalization(client):
    token = eval_token(
        client, allergens=[" Peanuts ", "peanut", "Tree-Nuts", "Milk", "", "Sesame"]
    )
    assert me(client, token)["allergens"] == ["peanut", "tree_nut", "dairy", "sesame"]
    assert me(client, eval_token(client, allergens=["nuts"]))["allergens"] == [
        "peanut", "tree_nut",
    ]


def test_city_handling(client):
    assert me(client, eval_token(client, city=" mumbai "))["city"] == "Mumbai"
    unknown = me(client, eval_token(client, city="Jaipur"))
    assert unknown["city"] == "Jaipur"
    assert (unknown["lat"], unknown["lng"]) == services.CITY_CENTROIDS["Bengaluru"]


def test_signup_login_me(client):
    res = client.post("/api/auth/signup", json={**CREDS, "name": "Asha"})
    assert res.status_code == 200, res.text
    user = res.json()["user"]
    assert (user["diet"], user["allergens"], user["city"], user["budget"]) == (
        "nonveg", [], "Bengaluru", 500,
    )
    assert "password_hash" not in user

    res = client.post("/api/auth/login", json={**CREDS, "email": " Asha@Example.com "})
    assert res.status_code == 200, res.text
    assert me(client, res.json()["token"])["id"] == user["id"]


def test_duplicate_email(client):
    client.post("/api/auth/signup", json=CREDS)
    res = client.post("/api/auth/signup", json={**CREDS, "email": "ASHA@example.com"})
    assert res.status_code == 409
    assert error_code(res) == "EMAIL_TAKEN"


@pytest.mark.parametrize(
    "body",
    [
        {**CREDS, "password": "wrong-password"},
        {**CREDS, "email": "nobody@example.com"},
        {**CREDS, "password": "x" * 100},
    ],
)
def test_bad_credentials(client, body):
    client.post("/api/auth/signup", json=CREDS)
    res = client.post("/api/auth/login", json=body)
    assert res.status_code == 401
    assert error_code(res) == "INVALID_CREDENTIALS"


@pytest.mark.parametrize(
    "changes", [{"password": "short"}, {"password": "é" * 37}, {"email": "not-an-email"}]
)
def test_signup_validation(client, changes):
    res = client.post("/api/auth/signup", json={**CREDS, **changes})
    assert res.status_code == 422
    assert error_code(res) == "VALIDATION_ERROR"


def test_validation_error_does_not_echo_password(client):
    res = client.post("/api/auth/signup", json={"password": "very-secret-value"})
    assert res.status_code == 422
    assert "very-secret-value" not in res.text


@pytest.mark.parametrize("headers", [{}, bearer("garbage"), {"Authorization": "Basic abc"}])
def test_me_requires_valid_token(client, headers):
    res = client.get("/api/auth/me", headers=headers)
    assert res.status_code == 401
    assert error_code(res) == "INVALID_TOKEN"
    assert res.headers["www-authenticate"] == "Bearer"


def test_profile_update_ignores_user_id(client):
    other = me(client, eval_token(client))
    token = eval_token(client)
    before = me(client, token)
    res = client.put(
        "/api/auth/profile",
        headers=bearer(token),
        json={
            "user_id": other["id"],
            "diet": "jain",
            "allergens": ["Dairy"],
            "budget": 900,
            "address": "12 MG Road",
        },
    )
    assert res.status_code == 200, res.text
    after = me(client, token)
    assert after["id"] == before["id"]
    assert (after["diet"], after["allergens"], after["budget"], after["address"]) == (
        "jain", ["dairy"], 900, "12 MG Road",
    )
    assert after["city"] == "Bengaluru"


def test_profile_city_change_resets_coordinates(client):
    token = eval_token(client)

    def put(body):
        res = client.put("/api/auth/profile", headers=bearer(token), json=body)
        assert res.status_code == 200, res.text
        return res.json()

    moved = put({"city": "Pune"})
    assert (moved["lat"], moved["lng"]) == services.CITY_CENTROIDS["Pune"]
    exact = put({"lat": 18.6, "lng": 73.9})
    assert (exact["lat"], exact["lng"]) == (18.6, 73.9)
    same_city = put({"city": "pune", "budget": 600})
    assert (same_city["lat"], same_city["lng"]) == (18.6, 73.9)
    cleared = put({"lat": None, "lng": None})
    assert (cleared["lat"], cleared["lng"]) == services.CITY_CENTROIDS["Pune"]


@pytest.mark.parametrize("field", ["diet", "allergens", "city", "budget"])
def test_profile_rejects_null(client, field):
    token = eval_token(client)
    res = client.put("/api/auth/profile", headers=bearer(token), json={field: None})
    assert res.status_code == 422
    assert error_code(res) == "VALIDATION_ERROR"


def test_secrets_are_hashed(client, sessions):
    token = client.post("/api/auth/signup", json=CREDS).json()["token"]
    with sessions() as db:
        user = db.scalar(select(User))
        row = db.scalar(select(AuthToken))
        assert user.password_hash.startswith("$2b$")
        assert user.password_hash != CREDS["password"]
        assert row.token_hash != token
        assert len(row.token_hash) == 64


def test_resolve_user_from_token_and_expiry(sessions, monkeypatch):
    monkeypatch.setattr(settings, "token_ttl_days", 1)
    with sessions() as db:
        token = services.create_eval_user(db, "veg", [], "Delhi", 500)
        assert services.resolve_user_from_token(db, token).city == "Delhi"

        row = db.scalar(select(AuthToken))
        row.expires_at -= timedelta(days=2)
        db.commit()
        for bad in (token, "", None, "garbage"):
            with pytest.raises(services.ServiceError) as exc:
                services.resolve_user_from_token(db, bad)
            assert exc.value.code == services.AuthErrorCode.INVALID_TOKEN


def test_services_does_not_import_fastapi():
    code = "import sys, backend.services; sys.exit('fastapi' in sys.modules)"
    root = Path(__file__).resolve().parents[2]
    assert subprocess.run([sys.executable, "-c", code], cwd=root).returncode == 0
