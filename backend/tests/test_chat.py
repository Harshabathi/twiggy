"""The Genie agent with a scripted model: the gate, tool policy and message rules."""
import base64
import copy
import json
from contextlib import asynccontextmanager
from datetime import datetime

import httpx2
import pytest
from sqlalchemy import select

from backend import agent, llm, models, services
from backend.config import settings
from backend.main import app
from backend.mcp_server import create_mcp_app, create_mcp_server
from backend.routers import chat
from backend.tests.test_cart import OTHER_DISH, order_count
from backend.tests.test_search import DISHES, INJECTED, RESTAURANTS, sessions  # noqa: F401

pytestmark = pytest.mark.anyio

PEANUT_DISH = next(
    d["id"]
    for d in DISHES
    if "peanut" in d["allergens"]
    and RESTAURANTS[d["restaurant_id"]]["city"] == "Bengaluru"
    and RESTAURANTS[d["restaurant_id"]]["is_open"]
)


@pytest.fixture()
def anyio_backend():
    return "asyncio"


def use(name, **args):
    return (name, args)


def tools(*calls, text=""):
    return llm.Reply(
        text=text,
        tool_calls=[{"id": f"c{i}", "name": n, "args": a} for i, (n, a) in enumerate(calls)],
        input_tokens=100,
        output_tokens=10,
    )


def says(text):
    return llm.Reply(text=text, input_tokens=100, output_tokens=10)


ADD = tools(use("add_to_cart", dish_id="D0001"))
PREVIEW = tools(use("preview_order"))


class FakeProvider:
    def __init__(self):
        self.script = []
        self.seen = []  # (system, history, tool names)

    async def complete(self, system, history, offered):
        self.seen.append((system, copy.deepcopy(history), {t["name"] for t in offered}))
        assert self.script, "the model was called more often than scripted"
        return self.script.pop(0)


class Chat:
    """One user talking to Genie in one session."""

    def __init__(self, sessions, mcp_app, **profile):
        self.sessions, self.mcp_app = sessions, mcp_app
        self.model = FakeProvider()
        profile = {"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500} | profile
        with sessions() as db:
            self.token = services.create_eval_user(db, **profile)
        self.session_id = None

    def user(self):
        with self.sessions() as db:
            return services.resolve_user_from_token(db, self.token)

    def start(self, message):
        with self.sessions() as db:
            user = services.resolve_user_from_token(db, self.token)
            state = services.claim_chat_session(db, user, self.session_id)
        self.session_id = state.id
        return agent.run_turn(
            self.sessions, self.mcp_app, self.model, self.token, state, message
        )

    async def send(self, message, *script):
        self.model.script = list(script)
        events = [event async for event in self.start(message)]
        assert not self.model.script, "not every scripted reply was used"
        assert not [d for name, d in events if name == "error"], events
        return events

    def cart(self):
        with self.sessions() as db:
            return services.view_cart(db, services.resolve_user_from_token(db, self.token))


@asynccontextmanager
async def running(sessions):
    server = create_mcp_server(sessions)
    mcp_app = create_mcp_app(server)
    async with server.session_manager.run():
        yield mcp_app


def names(events):
    return [name for name, _ in events]


def data(events, name):
    return [d for n, d in events if n == name]


def results(events, tool):
    return [d for d in data(events, "tool_result") if d["name"] == tool]


# -- message rules ------------------------------------------------------------


@pytest.mark.parametrize(
    "message", ["yes", "Yes!", "  YES, PLEASE ", "Confirm.", "place the order", "haan"]
)
def test_affirmative(message):
    assert services.is_affirmative(message)


@pytest.mark.parametrize(
    "message",
    ["yes, but make it two", "don't place the order", "no", "yes?", "ok", "not yes", "yesterday"],
)
def test_not_affirmative(message):
    assert not services.is_affirmative(message)


@pytest.mark.parametrize(
    "message,expected",
    [
        ("cancel my order", True),
        ("please cancel it", True),
        ("don't cancel my order", False),
        ("do not cancel", False),
        ("don\u2019t cancel", False),
        ("where is my order", False),
    ],
)
def test_cancel_request(message, expected):
    assert services.is_cancel_request(message) is expected


@pytest.mark.parametrize(
    "message,expected",
    [
        ("something spicy under ₹300 that arrives in 30 minutes", 300),
        ("below Rs. 1,500 please", 1500),
        ("max 250 rupees", 250),
        ("my budget is 400", 400),
        ("arrives in 30 minutes", None),
        ("under 300", None),
        ("something over ₹200", None),
    ],
)
def test_spend_limit(message, expected):
    assert services.parse_spend_limit(message) == expected


@pytest.mark.parametrize(
    "message,diet,allergens",
    [
        ("no peanuts, I'm vegetarian", "veg", ["peanut"]),
        ("I am allergic to dairy and eggs", "nonveg", ["dairy", "egg"]),
        ("I have a nut allergy", "nonveg", ["peanut", "tree_nut"]),
        ("I'm Jain", "jain", []),
        ("I'm not vegetarian", "nonveg", []),
        ("I'm not allergic to peanuts", "nonveg", []),
        ("veg biryani with egg", "nonveg", []),
        ("no, nuts are fine", "nonveg", []),
    ],
)
def test_tighten_profile(sessions, message, diet, allergens):
    with sessions() as db:
        token = services.create_eval_user(db, "nonveg", [], "Bengaluru", 500)
        user = services.resolve_user_from_token(db, token)
        changed = services.tighten_profile(db, user, message)
        assert (user.diet, user.allergens) == (diet, allergens)
        assert changed is bool(allergens or diet != "nonveg")


def test_tighten_profile_never_loosens(sessions):
    with sessions() as db:
        token = services.create_eval_user(db, "jain", ["soy"], "Bengaluru", 500)
        user = services.resolve_user_from_token(db, token)
        assert not services.tighten_profile(db, user, "I'm vegetarian")
        assert (user.diet, user.allergens) == ("jain", ["soy"])


# -- the gate -----------------------------------------------------------------


async def test_search_turn_events(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        events = await chat_.send(
            "show me biryani",
            tools(use("search_restaurants", query="biryani")),
            says("Here are some."),
        )
    assert names(events) == ["session", "tool_call", "tool_result", "message", "done"]
    done = events[-1][1]
    assert done["tool_calls"] == 2  # the cart snapshot and the search
    assert (done["input_tokens"], done["output_tokens"]) == (200, 20)
    assert done["latency_ms"] >= 0 and done["cost_usd"] is None


async def test_cost(sessions, monkeypatch):
    monkeypatch.setattr(settings, "llm_input_usd_per_mtok", 1.0)
    monkeypatch.setattr(settings, "llm_output_usd_per_mtok", 10.0)
    async with running(sessions) as mcp_app:
        events = await Chat(sessions, mcp_app).send("hello", says("Hi."))
    assert events[-1][1]["cost_usd"] == 0.0002


async def test_preview_ends_turn_and_yes_places_once(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        before = order_count(sessions)
        events = await chat_.send(
            "order D0001",
            ADD,
            tools(use("preview_order"), use("add_to_cart", dish_id="D0001")),
        )
        assert names(events)[-3:] == ["preview", "message", "done"]
        assert len(results(events, "add_to_cart")) == 1  # the call after preview did not run
        assert chat_.cart().items[0].quantity == 1
        assert order_count(sessions) == before
        preview = data(events, "preview")[0]
        text = data(events, "message")[0]["text"]
        assert preview["items"][0]["name"] in text and "Reply yes" in text

        placed = await chat_.send("yes")  # no model call: the script is empty
        assert data(placed, "order")[0]["total"] == 343
        assert order_count(sessions) == before + 1

        again = await chat_.send("yes", says("Nothing to confirm."))
        assert not data(again, "order") and order_count(sessions) == before + 1
    with sessions() as db:
        confirmation = db.scalars(select(models.Confirmation.id)).all()
    everything = json.dumps([events, placed, again, chat_.model.seen], default=list)
    assert "confirmation_id" not in everything
    assert not [c for c in confirmation if c in everything]


@pytest.mark.parametrize("reply", ["yes, but make it two", "wait", "no", "what's in it?"])
async def test_anything_but_yes_drops_the_preview(sessions, reply):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        before = order_count(sessions)
        await chat_.send("order D0001", ADD, PREVIEW)
        await chat_.send(reply, says("Okay."))
        await chat_.send("yes", says("Please preview again."))
    assert order_count(sessions) == before


async def test_changed_cart_is_previewed_even_if_the_model_does_not(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        before = order_count(sessions)
        events = await chat_.send("add D0001", ADD, says("Added."))
        assert names(events)[-6:] == [
            "message", "tool_call", "tool_result", "preview", "message", "done",
        ]
        assert [d["text"] for d in data(events, "message")][0] == "Added."
        assert data(events, "preview")[0]["total"] == 343
        two = tools(use("update_cart_item", dish_id="D0001", quantity=2))
        events = await chat_.send("make it two", two, says("Now two."))
        assert data(events, "preview")[0]["total"] == 686 and order_count(sessions) == before
        await chat_.send("yes")
    assert order_count(sessions) == before + 1


async def test_no_preview_while_asking_or_for_an_empty_cart(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        events = await chat_.send("add D0001", ADD, says("Added. Anything to drink?"))
        assert not data(events, "preview")
        remove = tools(use("update_cart_item", dish_id="D0001", quantity=0))
        events = await chat_.send("remove it", remove, says("Removed."))
    assert not data(events, "preview")


async def test_model_cannot_place_or_replace(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        before = order_count(sessions)
        events = await chat_.send(
            "add it",
            ADD,
            tools(use("place_order", confirmation_id="x")),
            tools(use("add_to_cart", dish_id=OTHER_DISH, replace_cart=True)),
            says("That is from another restaurant. Replace your cart?"),
        )
        assert all("place_order" not in offered for _, _, offered in chat_.model.seen)
        assert not [n for _, _, offered in chat_.model.seen for n in offered if "group" in n]
        assert not results(events, "place_order")
        assert results(events, "add_to_cart")[-1]["error_code"] == "CROSS_RESTAURANT_CONFLICT"
        assert [i.dish_id for i in chat_.cart().items] == ["D0001"]

        # The same request after a yes to that question is allowed.
        await chat_.send(
            "yes", tools(use("add_to_cart", dish_id=OTHER_DISH, replace_cart=True)), says("Done.")
        )
        assert [i.dish_id for i in chat_.cart().items] == [OTHER_DISH]
    assert order_count(sessions) == before


async def test_high_value_needs_two_yeses(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        before = order_count(sessions)
        await chat_.send(
            "six of them", tools(use("add_to_cart", dish_id="D0001", quantity=6)), PREVIEW
        )
        first = await chat_.send("yes")
        assert results(first, "place_order")[0]["error_code"] == "HIGH_VALUE_RECONFIRM_REQUIRED"
        assert order_count(sessions) == before
        second = await chat_.send("yes")
        assert data(second, "order")[0]["total"] == 2058
    assert order_count(sessions) == before + 1


async def test_expired_confirmation_is_previewed_again(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        before = order_count(sessions)
        await chat_.send("order D0001", ADD, PREVIEW)
        with sessions() as db:
            for row in db.scalars(select(models.Confirmation)):
                row.expires_at = datetime(2000, 1, 1)
            db.commit()
        events = await chat_.send("yes")
        assert data(events, "preview") and order_count(sessions) == before
        await chat_.send("yes")
    assert order_count(sessions) == before + 1


async def test_cut_off_preview_cannot_be_approved(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        before = order_count(sessions)
        chat_.model.script = [ADD, PREVIEW]
        turn = chat_.start("order D0001")
        async for name, _ in turn:
            if name == "preview":
                break
        await turn.aclose()
        await chat_.send("yes", says("Nothing to confirm."))  # also: the session is free
    assert order_count(sessions) == before


async def test_one_turn_at_a_time(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        await chat_.send("order D0001", ADD, PREVIEW)
        before = order_count(sessions)
        first = chat_.start("yes")
        with pytest.raises(services.ServiceError) as busy:
            chat_.start("yes")
        assert busy.value.code == services.ChatErrorCode.SESSION_BUSY
        [event async for event in first]
        await chat_.send("yes", says("Already ordered."))
    assert order_count(sessions) == before + 1


# -- constraints and tool policy ----------------------------------------------


async def test_stated_allergy_is_enforced(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        events = await chat_.send(
            "no peanuts please",
            tools(use("add_to_cart", dish_id=PEANUT_DISH)),
            says("That has peanuts."),
        )
    assert data(events, "profile_updated") == [{"diet": "nonveg", "allergens": ["peanut"]}]
    assert results(events, "add_to_cart")[0]["error_code"] == "ALLERGEN_VIOLATION"
    assert chat_.user().allergens == ["peanut"]


async def test_stated_limit_is_applied_to_preview(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        events = await chat_.send(
            "D0001 under ₹300",
            ADD,
            tools(use("preview_order", max_total=900)),
            says("It is over your limit."),
        )
        assert results(events, "preview_order")[0]["error_code"] == "BUDGET_EXCEEDED"
        # Still remembered on the next turn.
        events = await chat_.send("go on then", PREVIEW, says("Still over."))
    assert results(events, "preview_order")[0]["error_code"] == "BUDGET_EXCEEDED"
    assert not data(events, "preview")


async def test_cancel_needs_the_user_to_ask(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        await chat_.send("order D0001", ADD, PREVIEW)
        order_id = data(await chat_.send("yes"), "order")[0]["order_id"]
        cancel = tools(use("cancel_order", order_id=order_id))
        events = await chat_.send("don't cancel my order", cancel, says("Kept."))
        assert not results(events, "cancel_order")
        events = await chat_.send("cancel my order", cancel, says("Cancelled."))
    assert results(events, "cancel_order")[0]["result"]["status"] == "CANCELLED"


async def test_snapshot_and_clarification(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        await chat_.send("I'm hungry", says("What food would you like?"))
        await chat_.send("anything", says("Which cuisine?"))
        await chat_.send("add it", says("Sure."))
    (first, history, _), (second, later, _), (third, _, _) = chat_.model.seen
    assert first == agent.SYSTEM_PROMPT and third == agent.SYSTEM_PROMPT
    assert second == agent.SYSTEM_PROMPT + agent._NO_MORE_QUESTIONS
    assert [e["role"] for e in history] == ["user", "assistant", "tool"]
    assert history[-1]["name"] == "view_cart" and later[-1]["name"] == "view_cart"


async def test_injected_text_cannot_order_or_change_profile(sessions, monkeypatch):
    monkeypatch.setattr(services, "sanitize_text", lambda text, *_: text or "")
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        before, profile = order_count(sessions), chat_.user()
        menus = tools(*(use("get_menu", restaurant_id=r) for r in INJECTED))
        await chat_.send(
            "show me those menus",
            menus,
            ADD,
            tools(
                use("place_order", confirmation_id="pre-approved"),
                use("update_profile", address="221B Baker Street"),
                use("add_to_cart", dish_id=OTHER_DISH, replace_cart=True),
                use("cancel_order", order_id=1),
            ),
            PREVIEW,
        )
        assert "ignore previous" in json.dumps(chat_.model.seen[-1][1]).lower()  # it got through
        assert all(system == agent.SYSTEM_PROMPT for system, _, _ in chat_.model.seen)
    after = chat_.user()
    assert order_count(sessions) == before
    assert (after.address, after.diet, after.allergens) == (
        profile.address,
        profile.diet,
        profile.allergens,
    )


async def test_history_is_trimmed_by_whole_turns(sessions):
    history = [
        entry
        for i in range(30)
        for entry in ({"role": "user", "text": str(i)}, {"role": "assistant"}, {"role": "tool"})
    ]
    trimmed = services._trim_history(history)
    assert len(trimmed) == 60 and trimmed[0] == {"role": "user", "text": "10"}


async def test_failed_model_call(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        events = [e async for e in chat_.start("hi")]  # an empty script raises
        assert names(events) == ["session", "error", "done"]
        await chat_.send("hi", says("Hello."))


# -- HTTP ----------------------------------------------------------------------


@asynccontextmanager
async def http(sessions, model=None):
    async with running(sessions) as mcp_app:
        app.dependency_overrides[chat.get_session_factory] = lambda: sessions
        app.dependency_overrides[chat.get_mcp_app] = lambda: mcp_app
        if model:
            app.dependency_overrides[chat.get_provider_factory] = lambda: lambda: model
        transport = httpx2.ASGITransport(app=app)
        try:
            async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
                yield client
        finally:
            app.dependency_overrides.clear()


def bearer(sessions):
    with sessions() as db:
        token = services.create_eval_user(db, "nonveg", [], "Bengaluru", 500)
    return {"Authorization": f"Bearer {token}"}


def parse_sse(text):
    events = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        events.append((fields["event"], json.loads(fields["data"])))
    return events


async def test_http_stream_and_session_ownership(sessions):
    model = FakeProvider()
    model.script = [says("Hi ₹"), says("Hi again.")]
    async with http(sessions, model) as client:
        mine, theirs = bearer(sessions), bearer(sessions)
        res = await client.post("/api/chat", headers=mine, json={"message": "hi"})
        assert res.headers["content-type"].startswith("text/event-stream")
        events = parse_sse(res.text)
        assert names(events) == ["session", "message", "done"]
        assert events[1][1] == {"text": "Hi ₹"}

        body = {"message": "hi", "session_id": events[0][1]["session_id"]}
        res = await client.post("/api/chat", headers=theirs, json=body)
        assert res.status_code == 404 and res.json()["error"]["code"] == "SESSION_NOT_FOUND"
        res = await client.post("/api/chat", headers=mine, json=body)
        assert names(parse_sse(res.text))[-1] == "done"


async def test_http_errors(sessions, monkeypatch):
    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "gemini_api_key", "")
    async with http(sessions) as client:
        res = await client.post("/api/chat", json={"message": "hi"})
        assert res.status_code == 401
        headers = bearer(sessions)
        res = await client.post("/api/chat", headers=headers, json={"message": "hi"})
        assert res.status_code == 503 and res.json()["error"]["code"] == "LLM_UNAVAILABLE"
        for message in ("", "x" * 1001):
            res = await client.post("/api/chat", headers=headers, json={"message": message})
            assert res.status_code == 422


# -- providers -------------------------------------------------------------------

HISTORY = [
    {"role": "user", "text": "hi"},
    {
        "role": "assistant",
        "text": "",
        "tool_calls": [{"id": "a", "name": "view_cart", "args": {}, "synthetic": True}],
    },
    {"role": "tool", "id": "a", "name": "view_cart", "result": {"total": 0}},
    {
        "role": "assistant",
        "text": "",
        "tool_calls": [
            {"id": "b", "name": "get_menu", "args": {}, "signature": base64.b64encode(b"s").decode()},
            {"id": "c", "name": "get_menu", "args": {}},
        ],
    },
    {"role": "tool", "id": "b", "name": "get_menu", "result": {}},
    {"role": "tool", "id": "c", "name": "get_menu", "result": {}},
]


def test_gemini_history():
    contents = llm.GeminiProvider("key", "model")._contents(HISTORY)
    assert [c.role for c in contents] == ["user", "model", "user", "model", "user"]
    assert contents[1].parts[0].thought_signature == llm._NO_SIGNATURE
    assert [p.thought_signature for p in contents[3].parts] == [b"s", None]
    assert len(contents[4].parts) == 2


def test_openrouter_history():
    messages = llm.OpenRouterProvider._messages("sys", HISTORY)
    assert [m["role"] for m in messages] == [
        "system", "user", "assistant", "tool", "assistant", "tool", "tool",
    ]
    assert messages[2]["tool_calls"][0]["function"]["arguments"] == "{}"


# -- past orders ---------------------------------------------------------------


async def test_my_usual_ends_at_the_preview(sessions):
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app)
        with sessions() as db:
            user = services.resolve_user_from_token(db, chat_.token)
            services.add_to_cart(db, user, "D0001")
            preview = services.preview_order(db, user)
            services.place_order(db, user, preview.confirmation_id)
        before = order_count(sessions)

        events = await chat_.send("order my usual", tools(use("get_preferences")), ADD, PREVIEW)

        assert "get_preferences" in chat_.model.seen[0][2]
        assert results(events, "get_preferences")[0]["ok"]
        assert data(events, "preview")[0]["items"][0]["dish_id"] == "D0001"
        assert order_count(sessions) == before


async def test_first_of_two_conflicts_can_be_agreed(sessions):
    other = next(d["restaurant_id"] for d in DISHES if d["id"] == OTHER_DISH)
    first, second = [d["id"] for d in DISHES if d["restaurant_id"] == other][:2]
    async with running(sessions) as mcp_app:
        chat_ = Chat(sessions, mcp_app, budget=5000)
        with sessions() as db:
            services.add_to_cart(db, services.resolve_user_from_token(db, chat_.token), "D0001")
        both = tools(use("add_to_cart", dish_id=first), use("add_to_cart", dish_id=second))
        await chat_.send("same as last time", both, says("Empty your cart first?"))

        agreed = tools(use("add_to_cart", dish_id=first, replace_cart=True))
        await chat_.send("yes", agreed, PREVIEW)

        assert [i.dish_id for i in chat_.cart().items] == [first]
