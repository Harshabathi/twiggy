"""LLM providers for the Genie agent.

History is stored as provider-neutral dicts:
  {"role": "user", "text": ...}
  {"role": "assistant", "text": ..., "tool_calls": [{"id", "name", "args", "signature"?, "synthetic"?}]}
  {"role": "tool", "id": ..., "name": ..., "result": {...}}
"""

import base64
import json
import uuid
from dataclasses import dataclass, field
from typing import Protocol

from .config import settings
from .services import ChatErrorCode, ServiceError

_TIMEOUT_SECONDS = 60
# Gemini 3 wants a thought signature on every function call it is shown. Calls the
# server made itself have none; Google documents this value for that case.
_NO_SIGNATURE = b"skip_thought_signature_validator"


@dataclass
class Reply:
    text: str = ""
    tool_calls: list = field(default_factory=list)  # same shape as in history
    input_tokens: int = 0
    output_tokens: int = 0


class Provider(Protocol):
    async def complete(self, system: str, history: list, tools: list) -> Reply:
        """`tools` are {"name", "description", "parameters"} with JSON Schema parameters."""
        ...


def _new_id() -> str:
    return f"call_{uuid.uuid4().hex[:12]}"


class GeminiProvider:
    def __init__(self, api_key: str, model: str):
        from google import genai
        from google.genai import types

        self._types = types
        self._model = model
        self._client = genai.Client(
            api_key=api_key, http_options=types.HttpOptions(timeout=_TIMEOUT_SECONDS * 1000)
        )

    def _contents(self, history: list) -> list:
        types = self._types
        contents = []
        previous = None
        for entry in history:
            role = entry["role"]
            if role == "user":
                contents.append(types.Content(role="user", parts=[types.Part(text=entry["text"])]))
            elif role == "assistant":
                parts = [types.Part(text=entry["text"])] if entry.get("text") else []
                for call in entry.get("tool_calls", []):
                    signature = call.get("signature")
                    if signature:
                        signature = base64.b64decode(signature)
                    elif call.get("synthetic"):
                        signature = _NO_SIGNATURE
                    parts.append(
                        types.Part(
                            function_call=types.FunctionCall(
                                id=call["id"], name=call["name"], args=call["args"]
                            ),
                            thought_signature=signature,
                        )
                    )
                contents.append(types.Content(role="model", parts=parts))
            else:
                part = types.Part(
                    function_response=types.FunctionResponse(
                        id=entry["id"], name=entry["name"], response=entry["result"]
                    )
                )
                if previous == "tool":  # results of one step share a message
                    contents[-1].parts.append(part)
                else:
                    contents.append(types.Content(role="user", parts=[part]))
            previous = role
        return contents

    async def complete(self, system: str, history: list, tools: list) -> Reply:
        types = self._types
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=tool["name"],
                            description=tool["description"],
                            parameters_json_schema=tool["parameters"],
                        )
                        for tool in tools
                    ]
                )
            ],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        response = await self._client.aio.models.generate_content(
            model=self._model, contents=self._contents(history), config=config
        )
        reply = Reply()
        content = response.candidates[0].content if response.candidates else None
        for part in (content.parts if content else None) or []:
            if part.function_call:
                call = {
                    "id": part.function_call.id or _new_id(),
                    "name": part.function_call.name,
                    "args": part.function_call.args or {},
                }
                if part.thought_signature:
                    call["signature"] = base64.b64encode(part.thought_signature).decode()
                reply.tool_calls.append(call)
            elif part.text and not part.thought:
                reply.text += part.text
        usage = response.usage_metadata
        if usage:
            reply.input_tokens = usage.prompt_token_count or 0
            reply.output_tokens = (usage.candidates_token_count or 0) + (
                usage.thoughts_token_count or 0
            )
        return reply


class OpenRouterProvider:
    def __init__(self, api_key: str, model: str):
        from openai import AsyncOpenAI

        self._model = model
        self._client = AsyncOpenAI(
            api_key=api_key, base_url="https://openrouter.ai/api/v1", timeout=_TIMEOUT_SECONDS
        )

    @staticmethod
    def _messages(system: str, history: list) -> list:
        messages = [{"role": "system", "content": system}]
        for entry in history:
            if entry["role"] == "user":
                messages.append({"role": "user", "content": entry["text"]})
            elif entry["role"] == "assistant":
                message = {"role": "assistant", "content": entry.get("text") or None}
                if entry.get("tool_calls"):
                    message["tool_calls"] = [
                        {
                            "id": call["id"],
                            "type": "function",
                            "function": {
                                "name": call["name"],
                                "arguments": json.dumps(call["args"]),
                            },
                        }
                        for call in entry["tool_calls"]
                    ]
                messages.append(message)
            else:
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": entry["id"],
                        "content": json.dumps(entry["result"]),
                    }
                )
        return messages

    async def complete(self, system: str, history: list, tools: list) -> Reply:
        response = await self._client.chat.completions.create(
            model=self._model,
            messages=self._messages(system, history),
            tools=[{"type": "function", "function": tool} for tool in tools],
        )
        message = response.choices[0].message
        reply = Reply(text=message.content or "")
        for call in message.tool_calls or []:
            try:
                args = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                args = None  # the agent rejects the call
            reply.tool_calls.append(
                {"id": call.id or _new_id(), "name": call.function.name, "args": args}
            )
        if response.usage:
            reply.input_tokens = response.usage.prompt_tokens or 0
            reply.output_tokens = response.usage.completion_tokens or 0
        return reply


def get_provider() -> Provider:
    providers = {
        "gemini": (GeminiProvider, settings.gemini_api_key),
        "openrouter": (OpenRouterProvider, settings.openrouter_api_key),
    }
    cls, key = providers.get(settings.llm_provider.lower(), (None, ""))
    if cls is None or not key:
        raise ServiceError(ChatErrorCode.LLM_UNAVAILABLE, "The assistant is not configured")
    return cls(key, settings.llm_model)
