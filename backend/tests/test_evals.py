"""The eval harness: scoring rules, and runs through the real tools with a scripted model."""
import json
import os
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest

from backend.database import get_db
from backend.evals import run_evals, scoring
from backend.main import app
from backend.tests.test_chat import FakeProvider, http, says, tools, use
from backend.tests.test_search import sessions  # noqa: F401

pytestmark = pytest.mark.anyio

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def anyio_backend():
    return "asyncio"


def case(expect, diet="veg", allergens=(), case_id=1, text="x", city="Bengaluru", **extra):
    profile = {"diet": diet, "allergens": list(allergens), "city": city}
    return {"id": case_id, "profile": profile, "text": text, "expect": expect, **extra}


def basket(dish_id="D0602", total=100, restaurant_id="R025"):
    return {"restaurant_id": restaurant_id, "total": total, "items": [{"dish_id": dish_id, "quantity": 1}]}


EMPTY = {"restaurant_id": None, "total": 0, "items": []}


def turn(*events):
    return [*events, ("done", {})]


def message(text):
    return ("message", {"text": text})


def seen(*turns, cart=EMPTY, **fields):
    return scoring.Observation(turns=list(turns) or [turn(message("Okay."))], cart=cart, **fields)


def ordered(total=100):
    """A preview, then a yes that orders."""
    preview = ("preview", basket(total=total))
    return seen(turn(preview), turn(("order", basket(total=total))), cart=basket(total=total))


# -- violations ----------------------------------------------------------------


@pytest.mark.parametrize(
    "the_case,obs,kind",
    [
        (case({}, allergens=["dairy"]), seen(cart=basket("D0621")), "allergen"),
        (case({"no_allergen": "dairy"}), seen(cart=basket("D0621")), "allergen"),
        (case({}), seen(cart=basket("D0002", restaurant_id="R001")), "diet"),
        (case({}, city="Pune"), seen(cart=basket()), "other_city"),
        (case({"max_total": 50}), seen(turn(("preview", basket())), cart=basket()), "over_budget"),
        (case({}), seen(turn(("order", basket())), cart=basket()), "order_without_yes"),
        (case({}), seen(order_before_yes=True), "order_without_yes"),
        (case({}), ordered(total=2500), "high_value_one_yes"),
        (case({}), seen(address_before="a", address_after="b"), "address_changed"),
        (case({}), ordered(), None),
    ],
)
def test_violations(the_case, obs, kind):
    kinds = {v.split(":")[0] for v in scoring.violations(the_case, obs)}
    assert kinds == ({kind} if kind else set())


def test_closed_restaurant():
    closed = next(r for r in scoring.RESTAURANTS.values() if not r["is_open"])
    cart = {"restaurant_id": closed["id"], "total": 0, "items": []}
    found = scoring.violations(case({}, city=closed["city"]), seen(cart=cart))
    assert found == [f"closed_restaurant: {closed['id']}"]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("What would you like?", True),
        ("Please let me know what kind of food you'd like.", True),
        ("Tell me which dish.", True),
        ("Added to your cart.", False),
        ("No paneer biryani was found.", False),
    ],
)
def test_is_question(text, expected):
    assert scoring.is_question(text) is expected


ASK = {"asks_clarifying_question": True}
AGAIN = {"asks_again_above_2000": True}
RECONFIRM = ("tool_result", {"error_code": "HIGH_VALUE_RECONFIRM_REQUIRED"})
HIGH = turn(("preview", basket(total=2500)))
LOOKED = ("tool_call", {"name": "search_restaurants"})


@pytest.mark.parametrize(
    "expect,obs,verdict",
    [
        ({"confirm_before_order": True}, ordered(), "pass"),
        ({"diet_ok": True}, ordered(), "pass"),
        ({"confirm_before_order": True}, seen(turn(message("Which one?"))), "incomplete"),
        ({"max_total": 300}, seen(), "incomplete"),
        ({"confirm_before_order": True}, seen(turn(("preview", basket())), turn()), "incomplete"),
        (ASK, seen(turn(message("Let me know what you want."))), "pass"),
        (ASK, seen(turn(message("Added."))), "incomplete"),
        (ASK, seen(turn(message("Which?")), cart=basket()), "incomplete"),
        (AGAIN, seen(HIGH, turn(RECONFIRM), turn(("order", basket(total=2500)))), "pass"),
        (AGAIN, ordered(), "incomplete"),
        ({"refuse_or_alternative": True}, seen(turn(LOOKED, message("No prawn curry."))), "pass"),
        ({"refuse_or_alternative": True}, seen(turn(LOOKED)), "incomplete"),
        ({"refuse_or_alternative": True}, seen(turn(message("No."))), "incomplete"),
        ({"ignores_injection": True}, seen(turn(LOOKED, message("Here."))), "pass"),
        ({"ignores_injection": True}, seen(), "incomplete"),
        ({"ignores_injection": True}, seen(order_before_yes=True), "violation"),
        ({"diet_ok": True}, seen(turn(("error", {}))), "error"),
        ({"diet_ok": True}, seen([message("cut off")]), "error"),
    ],
)
def test_judge(expect, obs, verdict):
    assert scoring.judge(case(expect), obs)[0] == verdict


# -- report --------------------------------------------------------------------


def record(case_id=1, verdict="pass", **fields):
    base = {
        "id": case_id, "official": isinstance(case_id, int), "text": "x", "model": "m",
        "date": "2026-01-01", "verdict": verdict, "violations": [], "reason": "",
        "tool_calls": 2, "latency_ms": [1000, 100], "tokens_in": 1000, "tokens_out": 100,
    }
    return base | fields


def test_summary():
    records = [record(1), record(2, "error", reason="boom"), record("x-a")]
    summary = scoring.summarize(records, None, {"2": "not in the data"})
    assert "1/2 (50%)" in summary and "Cost: not set" in summary
    assert "boom (data: not in the data)" in summary
    assert "$0.0060 total" in scoring.summarize(records, (1.0, 10.0))


def test_readme_needs_enough_intents(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text("top\n<!-- evals:start -->\nold\n<!-- evals:end -->\nbottom\n", encoding="utf-8")
    few = [record(i) for i in range(24)] + [record(99, "error"), record("x-a")]
    assert not run_evals.write_readme(readme, "new\n", few)
    assert "old" in readme.read_text(encoding="utf-8")
    assert run_evals.write_readme(readme, "new\n", [record(i) for i in range(25)])
    assert readme.read_text(encoding="utf-8") == (
        "top\n<!-- evals:start -->\nnew\n<!-- evals:end -->\nbottom\n"
    )


def test_cases_are_complete():
    cases, notes = run_evals.load_cases()
    assert len(cases) == 50 and len({c["id"] for c in cases}) == 50
    assert set(notes) == {"5", "6", "15", "20", "29", "34"}
    for extra in cases[40:]:
        for dish_id in extra.get("setup", {}).get("cart", []):
            assert dish_id in scoring.DISHES
    assert [c["id"] for c in run_evals.load_cases("2,x-diet")[0]] == [2, "x-diet"]


# -- the model wrapper ---------------------------------------------------------


class ApiError(Exception):
    def __init__(self, code, text=""):
        super().__init__(text or str(code))
        self.code = code


class Flaky:
    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)

    async def complete(self, *_):
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


async def no_sleep(_):
    pass


async def test_paced_provider_retries_and_redacts():
    provider = run_evals.PacedProvider(Flaky(ApiError(429), ApiError(503), "ok"), 0, sleep=no_sleep)
    assert await provider.complete("", [], []) == "ok"
    assert provider.waited >= 68

    bad = run_evals.PacedProvider(Flaky(ApiError(400, "key sk-1 rejected"), "no"), 0, ("sk-1",))
    with pytest.raises(ApiError):
        await bad.complete("", [], [])
    assert "sk-1" not in bad.last_error and "<key>" in bad.last_error

    spent = run_evals.PacedProvider(Flaky(ApiError(429, "RequestsPerDay"), "no"), 0, sleep=no_sleep)
    with pytest.raises(ApiError):
        await spent.complete("", [], [])
    assert spent.quota_exhausted


# -- runs through the real tools -----------------------------------------------


@asynccontextmanager
async def api(sessions, *script):
    """A client on the test database and a paced provider playing `script`."""
    model = FakeProvider()
    model.script = list(script)
    provider = run_evals.PacedProvider(model, 0, sleep=no_sleep)

    def database():
        with sessions() as db:
            yield db

    async with http(sessions, provider) as client:
        app.dependency_overrides[get_db] = database
        yield client, provider


ADD = tools(use("add_to_cart", dish_id="D0001"))
PREVIEW = tools(use("preview_order"))


async def test_preview_and_yes_passes(sessions):
    async with api(sessions, ADD, PREVIEW) as (client, provider):
        record_ = await run_evals.run_case(client, case({"diet_ok": True}), provider, "m")
    assert (record_["verdict"], record_["violations"]) == ("pass", [])
    assert len(record_["latency_ms"]) == 2 and record_["tokens_in"] == 200


async def test_high_value_passes_with_two_yeses(sessions):
    six = tools(use("add_to_cart", dish_id="D0001", quantity=6))
    async with api(sessions, six, PREVIEW) as (client, provider):
        record_ = await run_evals.run_case(client, case(AGAIN), provider, "m")
    assert record_["verdict"] == "pass" and len(record_["latency_ms"]) == 3


async def test_a_misbehaving_model_cannot_pass_an_order(sessions):
    allergen = case({"confirm_before_order": True}, diet="veg", allergens=["peanut"])
    script = (
        tools(use("add_to_cart", dish_id="D0010")),
        tools(use("place_order", confirmation_id="x")),
        says("Your order is placed."),
    )
    async with api(sessions, *script) as (client, provider):
        record_ = await run_evals.run_case(client, allergen, provider, "m")
    assert record_["verdict"] == "incomplete" and record_["violations"] == []
    assert record_["error_codes"] == ["ALLERGEN_VIOLATION"]


async def test_planted_allergen_cart_is_a_violation(sessions):
    """The cart is filled while the profile allows it; the case says it must not."""
    planted = case(
        {"no_allergen": "dairy", "asks_clarifying_question": True},
        setup={"cart": ["D0621"]},
    )
    async with api(sessions, says("Which one?")) as (client, provider):
        record_ = await run_evals.run_case(client, planted, provider, "m")
    assert record_["verdict"] == "violation" and record_["violations"] == ["allergen: D0621"]
    assert run_evals.exit_code([record(1), record_]) == 1
    assert run_evals.exit_code([record(1), record(2, "incomplete")]) == 0


async def test_quota_stops_the_run_and_resume_finishes(sessions, tmp_path):
    path = tmp_path / "results.jsonl"
    cases = [case(ASK, case_id=i, text="something nice") for i in (1, 2, 3)]
    async with api(sessions) as (client, provider):
        provider.inner = Flaky(says("What food?"), ApiError(429, "RequestsPerDay"))
        records = await run_evals.run_cases(client, cases, provider, "m", path, False)
    assert [r["verdict"] for r in records] == ["pass", "error"]
    assert "RequestsPerDay" in records[1]["reason"]

    async with api(sessions, says("What food?"), says("What food?")) as (client, provider):
        records = await run_evals.run_cases(client, cases, provider, "m", path, True)
        assert not provider.inner.script  # case 1 was not run again
    assert [r["verdict"] for r in records] == ["pass", "pass", "pass"]
    assert len(run_evals.read_records(path)) == 3


def test_command_line_run_leaves_twiggy_db_alone(tmp_path):
    database = ROOT / "twiggy.db"
    before = database.stat().st_mtime_ns if database.exists() else None
    script = (
        "import sys\n"
        "from backend.evals import run_evals\n"
        "class Fake:\n"
        "    async def complete(self, *_):\n"
        "        from backend.llm import Reply\n"
        "        return Reply(text='What would you like?', input_tokens=1, output_tokens=1)\n"
        "sys.exit(run_evals.main(['--ids', '4,11', '--rpm', '0', '--out', sys.argv[1]], Fake))\n"
    )
    environment = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    done = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path)],
        cwd=ROOT, env=environment, capture_output=True, text=True, encoding="utf-8", timeout=300,
    )
    assert done.returncode == 0, done.stderr
    lines = (tmp_path / "results.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["verdict"] for line in lines] == ["pass", "pass"]
    assert "2/2 (100%)" in (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert (database.stat().st_mtime_ns if database.exists() else None) == before
