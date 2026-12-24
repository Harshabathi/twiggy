"""Eval harness (M6): run the sample intents end to end through /api/chat.

    python -m backend.evals.run_evals [--ids 1,5] [--resume] [--model ID] [--write-readme]

The app runs in-process on a temporary database. Nothing from `backend` that
reads settings is imported until DATABASE_URL points at that file.
"""
import argparse
import asyncio
import json
import logging
import os
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from . import scoring

logger = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
EXTRA = Path(__file__).with_name("extra_cases.json")
README_START, README_END = "<!-- evals:start -->", "<!-- evals:end -->"
MIN_README_INTENTS = 25
_ATTEMPTS = 5
_TRANSIENT_CODES = {429, 500, 502, 503, 504}
_TRANSIENT_NAMES = ("ConnectError", "ConnectTimeout", "ReadTimeout", "ServerError", "APIConnectionError")


class PacedProvider:
    """Wraps the real provider: spaces calls, retries passing errors, notes the rest.

    The agent turns any provider error into one `error` event, so the reason and
    the daily-quota flag are kept here.
    """

    def __init__(self, inner, rpm: float, secrets: tuple = (), sleep=asyncio.sleep):
        self.inner = inner
        self.gap = 60 / rpm if rpm > 0 else 0
        self.secrets = [s for s in secrets if s]
        self.sleep = sleep
        self.waited = 0.0  # seconds of pacing, retries and failed attempts
        self.last_call = 0.0
        self.last_error: str | None = None
        self.quota_exhausted = False

    async def _wait(self, seconds: float) -> None:
        self.waited += seconds
        await self.sleep(seconds)

    async def complete(self, system: str, history: list, tools: list):
        for attempt in range(1, _ATTEMPTS + 1):
            pause = self.gap - (time.monotonic() - self.last_call)
            if pause > 0:
                await self._wait(pause)
            started = self.last_call = time.monotonic()
            try:
                return await self.inner.complete(system, history, tools)
            except Exception as exc:
                self.waited += time.monotonic() - started
                text = str(exc)
                for secret in self.secrets:
                    text = text.replace(secret, "<key>")
                self.last_error = f"{type(exc).__name__}: {text[:300]}"
                if "PerDay" in text:
                    self.quota_exhausted = True
                    raise
                code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                transient = code in _TRANSIENT_CODES or type(exc).__name__ in _TRANSIENT_NAMES
                if not transient or attempt == _ATTEMPTS:
                    raise
                logger.warning("Model call failed (%s), retrying", type(exc).__name__)
                await self._wait(60 if code == 429 else 8)


# ---------------------------------------------------------------------------
# One case
# ---------------------------------------------------------------------------


def parse_sse(text: str) -> list:
    events = []
    for block in text.replace("\r\n", "\n").strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.split("\n") if ": " in line)
        if "event" in fields:  # anything else is a comment ping
            events.append((fields["event"], json.loads(fields["data"])))
    return events


async def _json(client, method: str, url: str, **kwargs):
    response = await client.request(method, url, **kwargs)
    response.raise_for_status()
    return response.json()


async def _has_order(client, headers) -> bool:
    response = await client.get("/api/orders/latest", headers=headers)
    if response.status_code == 404:
        return False
    response.raise_for_status()
    return True


async def run_case(client, case: dict, provider: PacedProvider, model: str) -> dict:
    """A new user, the request, a "yes" for each preview, then the verdict."""
    profile = case["profile"]
    body = {
        "diet": profile["diet"],
        "allergens": profile["allergens"],
        "city": profile["city"],
        "budget": profile.get("budget", 500),
    }
    token = (await _json(client, "POST", "/api/eval/token", json=body))["token"]
    headers = {"Authorization": f"Bearer {token}"}
    for dish_id in case.get("setup", {}).get("cart", []):
        await _json(client, "POST", "/api/cart/items", headers=headers, json={"dish_id": dish_id})

    setup = await _json(client, "GET", "/api/cart", headers=headers)
    before = await _json(client, "GET", "/api/auth/me", headers=headers)
    latency, session = [], None
    provider.last_error = None

    async def turn(message: str) -> list:
        nonlocal session
        waited = provider.waited
        response = await client.post(
            "/api/chat", headers=headers, json={"message": message, "session_id": session}
        )
        response.raise_for_status()
        events = parse_sse(response.text)
        for name, data in events:
            if name == "session":
                session = data["session_id"]
            elif name == "done":
                latency.append(max(0, data["latency_ms"] - int((provider.waited - waited) * 1000)))
        return events

    turns = [await turn(case["text"])]
    obs = scoring.Observation(
        turns=turns,
        cart=await _json(client, "GET", "/api/cart", headers=headers),
        setup_items=setup["items"],
        address_before=before["address"],
        order_before_yes=await _has_order(client, headers),
    )
    previews = obs.data("preview")
    if previews and not obs.errored:
        turns.append(await turn("yes"))
        if previews[-1]["total"] > scoring.HIGH_VALUE and not obs.data("order"):
            turns.append(await turn("yes"))
    obs.address_after = (await _json(client, "GET", "/api/auth/me", headers=headers))["address"]

    verdict, broken, reason = scoring.judge(case, obs)
    if verdict == "error" and provider.last_error:
        reason = provider.last_error
    done = obs.data("done")
    return {
        "id": case["id"],
        "official": isinstance(case["id"], int),
        "text": case["text"],
        "model": model,
        "date": date.today().isoformat(),
        "verdict": verdict,
        "violations": broken,
        "reason": reason,
        "tool_calls": sum(d["tool_calls"] for d in done),
        "latency_ms": latency,
        "tokens_in": sum(d["input_tokens"] for d in done),
        "tokens_out": sum(d["output_tokens"] for d in done),
        "tools": [d["name"] for d in obs.data("tool_call")],
        "arguments": [d["arguments"] for d in obs.data("tool_call")],
        "error_codes": obs.codes(),
        "reply": " / ".join(d["text"] for d in obs.data("message"))[:500],
    }


# ---------------------------------------------------------------------------
# Many cases
# ---------------------------------------------------------------------------


def load_cases(ids: str | None = None) -> tuple[list, dict]:
    with open(ROOT / "backend" / "dataset" / "intents.json", encoding="utf-8") as f:
        cases = json.load(f)
    with open(EXTRA, encoding="utf-8") as f:
        extra = json.load(f)
    cases += extra["cases"]
    if ids:
        wanted = [int(i) if i.isdigit() else i for i in (s.strip() for s in ids.split(","))]
        unknown = set(wanted) - {c["id"] for c in cases}
        if unknown:
            raise SystemExit(f"Unknown case ids: {sorted(map(str, unknown))}")
        cases = [c for c in cases if c["id"] in wanted]
    return cases, extra["notes"]


def read_records(path: Path) -> dict:
    """The latest record of each case."""
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return {r["id"]: r for r in map(json.loads, f)}


async def run_cases(client, cases, provider, model: str, path: Path, resume: bool) -> list:
    """Run what is left, saving each record at once. Returns records in case order."""
    path.parent.mkdir(parents=True, exist_ok=True)
    records = read_records(path) if resume else {}
    records = {key: r for key, r in records.items() if r["model"] == model}
    if not resume:
        path.write_text("", encoding="utf-8")

    for number, case in enumerate(cases, 1):
        previous = records.get(case["id"])
        if previous and previous["verdict"] != "error":
            continue
        record = await run_case(client, case, provider, model)
        records[case["id"]] = record
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        print(f"[{number}/{len(cases)}] {record['id']}: {record['verdict']} {record['reason']}"[:160], flush=True)
        if provider.quota_exhausted:
            print("Daily quota reached. Run again later with --resume.")
            break
    return [records[c["id"]] for c in cases if c["id"] in records]


def write_readme(path: Path, summary: str, records: list) -> bool:
    """Replace the results block only. Refuses a run too small to publish."""
    finished = sum(r["official"] and r["verdict"] != "error" for r in records)
    text = path.read_text(encoding="utf-8")
    start, end = text.find(README_START), text.find(README_END)
    if finished < MIN_README_INTENTS:
        print(f"README not changed: {finished} official intents finished, {MIN_README_INTENTS} needed.")
        return False
    if start < 0 or end < start:
        print("README not changed: the results markers are missing.")
        return False
    block = f"{README_START}\n{summary}{README_END}"
    path.write_text(text[:start] + block + text[end + len(README_END) :], encoding="utf-8")
    return True


def exit_code(records: list) -> int:
    return 1 if any(r["violations"] for r in records) else 0


async def _run(args, cases, notes, provider_factory) -> int:
    import httpx2

    from .. import llm
    from ..config import settings
    from ..database import engine
    from ..main import app
    from ..routers import chat
    from ..seed import seed
    from ..services import ServiceError

    logging.getLogger().setLevel(logging.WARNING)  # main.py turns on INFO
    try:
        inner = (provider_factory or llm.get_provider)()
    except ServiceError as exc:
        print(f"{exc.message}: set the API key for {settings.llm_provider} in .env")
        return 2

    seed()
    provider = PacedProvider(inner, args.rpm, (settings.gemini_api_key, settings.openrouter_api_key))
    app.dependency_overrides[chat.get_provider_factory] = lambda: lambda: provider
    out = Path(args.out)
    try:
        async with app.router.lifespan_context(app):
            transport = httpx2.ASGITransport(app=app)
            async with httpx2.AsyncClient(
                transport=transport, base_url="http://localhost:8000", timeout=None
            ) as client:
                records = await run_cases(
                    client, cases, provider, settings.llm_model, out / "results.jsonl", args.resume
                )
    finally:
        app.dependency_overrides.clear()
        engine.dispose()  # or Windows cannot delete the temporary file

    rates = settings.llm_input_usd_per_mtok, settings.llm_output_usd_per_mtok
    summary = scoring.summarize(records, None if None in rates else rates, notes)
    (out / "summary.md").write_text(summary, encoding="utf-8")
    print("\n" + summary)
    if args.write_readme:
        write_readme(ROOT / "README.md", summary, records)
    return exit_code(records)


def main(argv: list | None = None, provider_factory=None) -> int:
    parser = argparse.ArgumentParser(description="Run the Twiggy Genie evals.")
    parser.add_argument("--ids", help="comma-separated case ids, e.g. 1,5,x-diet")
    parser.add_argument("--resume", action="store_true", help="skip cases already finished")
    parser.add_argument("--model", help="model id, instead of LLM_MODEL")
    parser.add_argument("--rpm", type=float, default=12, help="model calls per minute, 0 for no limit")
    parser.add_argument("--write-readme", action="store_true")
    parser.add_argument("--out", default=str(ROOT / "backend" / "evals" / "results"))
    args = parser.parse_args(argv)
    cases, notes = load_cases(args.ids)

    if "backend.database" in sys.modules:
        raise RuntimeError("Run the evals in a new process, so twiggy.db cannot be touched")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # ₹ on a Windows console

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        os.environ["DATABASE_URL"] = f"sqlite:///{Path(folder, 'evals.db').as_posix()}"
        if args.model:
            os.environ["LLM_MODEL"] = args.model
        return asyncio.run(_run(args, cases, notes, provider_factory))


if __name__ == "__main__":
    raise SystemExit(main())
