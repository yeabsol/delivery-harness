"""Runtime model access, kept separate from any developer's own subscription.

A model is named `provider:model-id`. Providers are candidates until `scripts/probe_models.py`
has recorded a real answer from them.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

import httpx2

from .config import Settings
from .redact import redact_text

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
GROQ_URL = "https://api.groq.com/openai/v1"
OPENROUTER_URL = "https://openrouter.ai/api/v1"


class ModelError(Exception):
    def __init__(self, message: str, status: int | None = None, quota: dict[str, str] | None = None):
        super().__init__(redact_text(message))
        self.status, self.quota = status, quota or {}


@dataclass(frozen=True)
class ModelAnswer:
    text: str
    provider: str
    requested_model: str
    reported_model: str | None
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: int
    quota: dict[str, str]
    finish: str | None = None  # "length" means that the answer was cut off
    cost_usd: float | None = None  # what the provider says that this call cost

    def record(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class Provider:
    name: str
    base_url: str
    dialect: str  # "openai" or "anthropic"
    api_key: str = field(repr=False)


def providers(settings: Settings) -> dict[str, Provider]:
    """Only providers that have credentials. Nothing is assumed to work because it is listed."""
    found = [
        ("gemini", GEMINI_URL, "openai", settings.gemini_api_key),
        ("groq", GROQ_URL, "openai", settings.groq_api_key),
        ("openrouter", OPENROUTER_URL, "openai", settings.openrouter_api_key),
        ("simhours", settings.model_openai_base_url, "openai", settings.model_api_key),
        ("simhours-anthropic", settings.model_anthropic_base_url, "anthropic", settings.model_api_key),
    ]
    return {name: Provider(name, url.rstrip("/"), dialect, key) for name, url, dialect, key in found if url and key}


def resolve(settings: Settings, name: str) -> tuple[Provider, str]:
    provider, _, model = name.partition(":")
    known = providers(settings)
    if not model or provider not in known:
        raise ModelError(f"model {name!r} needs a configured provider; configured: {sorted(known) or 'none'}")
    return known[provider], model


def is_free(name: str) -> bool:
    """Our Gemini and Groq accounts have no billing, and OpenRouter marks its free models. Everything else may cost money."""
    return name.partition(":")[0] in ("gemini", "groq") or name.startswith("openrouter:") and name.endswith(":free")


def model_id(name: str) -> str:
    """The model itself, whichever provider serves it."""
    return name.partition(":")[2].rsplit("/", 1)[-1].removesuffix(":free").lower()


def require_distinct(settings: Settings) -> tuple[str, str]:
    """The examiner must be a different model from the builder, even through another provider."""
    builder, examiner = settings.builder_model, settings.examiner_model
    if not builder or not examiner:
        raise ModelError("HARNESS_BUILDER_MODEL and HARNESS_EXAMINER_MODEL must both be set")
    ids = [model_id(name) for name in (builder, examiner)]
    if ids[0] == ids[1]:
        raise ModelError("the examiner must use a different model from the builder")
    return builder, examiner


def at_dispatch(may_leave: Callable[[], None] | None) -> dict[str, list[Any]]:
    """Hooks for an HTTP client that ask `may_leave` at the last moments before a request goes out. Opening the connection can take seconds,
    so the second question comes from the transport itself, right before it writes the request."""
    if may_leave is None:
        return {}

    async def ready(request: httpx2.Request) -> None:
        watch_dispatch(request, may_leave)
    return {"request": [ready]}


def watch_dispatch(request: httpx2.Request, may_leave: Callable[[], None]) -> None:
    may_leave()

    async def trace(name: str, _info: dict[str, Any]) -> None:
        if name.endswith(".send_request_headers.started"):
            may_leave()
    request.extensions = {**request.extensions, "trace": trace}


async def ask(provider: Provider, model: str, prompt: str | list[dict[str, Any]], *, system: str | None = None,
              max_tokens: int = 1024, timeout_s: float = 60, temperature: float | None = None,
              effort: str | None = None, ceiling: tuple[float, float] | None = None, transport: httpx2.AsyncBaseTransport | None = None,
              may_leave: Callable[[], None] | None = None) -> ModelAnswer:
    """One request, no hidden retries: the caller owns the quota. `prompt` is a text or a list of messages. `may_leave` raises if the request
    must not leave any more. It is asked when the client is ready, and once more when the connection stands and the first byte would go out."""
    turns = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else list(prompt)
    if provider.dialect == "anthropic":
        # The base address may or may not end in /v1; the sandbox page has not been seen yet.
        url = provider.base_url.removesuffix("/v1") + "/v1/messages"
        headers = {"x-api-key": provider.api_key, "anthropic-version": "2023-06-01"}
        system = "\n\n".join([system or "", *(t["content"] for t in turns if t["role"] == "system")]).strip()
        body: dict[str, Any] = {"model": model, "max_tokens": max_tokens,
                                "messages": [t for t in turns if t["role"] != "system"]}
        if system:
            body["system"] = system
    else:
        url = provider.base_url + "/chat/completions"
        headers = {"Authorization": f"Bearer {provider.api_key}"}
        body = {"model": model, "max_tokens": max_tokens,
                "messages": ([{"role": "system", "content": system}] if system else []) + turns}
    if temperature is not None:
        body["temperature"] = temperature
    if effort and provider.dialect != "anthropic":
        body["reasoning_effort"] = effort
    if ceiling and provider.name == "openrouter":  # US dollars per million tokens; a dearer host of the same model is not used
        body["provider"] = {"max_price": {"prompt": ceiling[0], "completion": ceiling[1]}}

    started = time.monotonic()
    try:
        async with httpx2.AsyncClient(timeout=timeout_s, transport=transport, event_hooks=at_dispatch(may_leave)) as http:
            response = await http.post(url, headers=headers, json=body)
    except httpx2.HTTPError as error:
        raise ModelError(f"{provider.name}: {type(error).__name__}") from error
    latency = round((time.monotonic() - started) * 1000)
    quota = {k.lower(): v for k, v in response.headers.items() if "ratelimit" in k.lower() or k.lower() == "retry-after"}
    if response.status_code != 200:
        raise ModelError(f"{provider.name} answered HTTP {response.status_code}: {response.text[:300]}",
                         response.status_code, quota)
    data = response.json()
    usage = data.get("usage") or {}
    if provider.dialect == "anthropic":
        text = "".join(part.get("text", "") for part in data.get("content", []))
        tokens = usage.get("input_tokens"), usage.get("output_tokens")
        finish = {"max_tokens": "length"}.get(data.get("stop_reason"), data.get("stop_reason"))
    else:
        choice = (data.get("choices") or [{}])[0]
        text, finish = choice.get("message", {}).get("content") or "", choice.get("finish_reason")
        given, made, total = (usage.get(k) for k in ("prompt_tokens", "completion_tokens", "total_tokens"))
        # Gemini counts its hidden thinking only in the total. It is output that was used, so it belongs in the records.
        tokens = given, max(made or 0, total - given) if given is not None and total is not None else made
    cost = usage.get("cost") if provider.name == "openrouter" else None  # documented there, in US dollars; others are not known to say it
    return ModelAnswer(text, provider.name, model, data.get("model"), *tokens, latency, quota, finish,
                       float(cost) if isinstance(cost, (int, float)) and not isinstance(cost, bool) and cost >= 0 else None)


async def list_models(provider: Provider, *, transport: httpx2.AsyncBaseTransport | None = None) -> list[str]:
    if provider.dialect == "anthropic":
        raise ModelError("listing models is not supported for this provider")
    async with httpx2.AsyncClient(timeout=30, transport=transport) as http:
        response = await http.get(provider.base_url + "/models",
                                  headers={"Authorization": f"Bearer {provider.api_key}"})
    if response.status_code != 200:
        raise ModelError(f"{provider.name} answered HTTP {response.status_code}: {response.text[:300]}", response.status_code)
    return sorted(item["id"] for item in response.json().get("data", []))
