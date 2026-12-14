"""Model adapters against recorded-style answers (NOT live verification), settings and redaction."""

import asyncio
import json
import logging

import httpx2
import pytest

from harness.config import Settings
from harness.models import ModelError, Provider, ask, providers, require_distinct
from harness.redact import RedactingFormatter, split_secrets


def answering(status, body, headers=None, seen=None):
    def handle(request):
        if seen is not None:
            seen.append(request)
        return httpx2.Response(status, json=body, headers=headers)
    return httpx2.MockTransport(handle)


def test_openai_style_answer_is_measured():
    seen = []
    transport = answering(200, {"model": "m-1", "choices": [{"message": {"content": "ok"}}],
                                "usage": {"prompt_tokens": 7, "completion_tokens": 2}},
                          {"x-ratelimit-remaining-requests": "99"}, seen)
    answer = asyncio.run(ask(Provider("p", "https://x/v1", "openai", "key-123456"), "m", "hi", transport=transport))
    assert (answer.text, answer.input_tokens, answer.output_tokens, answer.reported_model) == ("ok", 7, 2, "m-1")
    assert answer.quota == {"x-ratelimit-remaining-requests": "99"}
    assert str(seen[0].url) == "https://x/v1/chat/completions" and "key-123456" not in json.dumps(answer.record())


@pytest.mark.parametrize("base", ["https://x", "https://x/v1"])
def test_anthropic_style_answer_is_measured(base):
    seen = []
    transport = answering(200, {"model": "m", "content": [{"type": "text", "text": "ok"}],
                                "usage": {"input_tokens": 3, "output_tokens": 1}}, seen=seen)
    answer = asyncio.run(ask(Provider("p", base, "anthropic", "key-123456"), "m", "hi", transport=transport))
    assert (answer.text, answer.input_tokens, answer.output_tokens) == ("ok", 3, 1)
    assert str(seen[0].url) == "https://x/v1/messages"


def test_quota_errors_are_reported_once_with_their_limits():
    seen = []
    with pytest.raises(ModelError) as caught:
        asyncio.run(ask(Provider("p", "https://x/v1", "openai", "key-123456"), "m", "hi",
                        transport=answering(429, {"error": "slow down"}, {"retry-after": "12"}, seen)))
    assert caught.value.status == 429 and caught.value.quota == {"retry-after": "12"} and len(seen) == 1


def test_gateway_settings_come_from_the_sandbox_variables():
    settings = Settings.from_env({
        "PORT": "9001", "SIMHOURS_WORKDIR": "/w", "SIMHOURS_GIT_REMOTE": "https://git.invalid/x",
        "SIMHOURS_MODEL_OPENAI_BASE_URL": "https://m.invalid/v1", "SIMHOURS_MODEL_ANTHROPIC_BASE_URL": "https://a.invalid",
        "SIMHOURS_MODEL_API_KEY": "gateway-key-1", "SIMHOURS_BUDGET_USD": "2.50"})
    assert (settings.port, settings.workdir.name, settings.budget_usd) == (9001, "w", 2.5)
    assert settings.git_remote == "https://git.invalid/x"
    assert {n: p.dialect for n, p in providers(settings).items()} == {"simhours": "openai", "simhours-anthropic": "anthropic"}
    assert "gateway-key-1" not in repr(settings) and "gateway-key-1" not in repr(providers(settings))


def test_a_provider_without_a_key_does_not_exist():
    assert providers(Settings.from_env({})) == {}


def test_builder_and_examiner_must_be_different_models():
    with pytest.raises(ModelError):
        require_distinct(Settings(builder_model="groq:openai/gpt-x", examiner_model="openrouter:gpt-x"))
    with pytest.raises(ModelError):
        require_distinct(Settings(builder_model="gemini:a"))
    assert require_distinct(Settings(builder_model="gemini:a", examiner_model="groq:b")) == ("gemini:a", "groq:b")


def test_logs_hide_known_and_recognisable_secrets():
    Settings.from_env({"HARNESS_GITHUB_TOKEN": "a-registered-secret"})
    formatter = RedactingFormatter("%(message)s")
    try:
        raise ValueError("a-registered-secret")
    except ValueError:
        import sys
        record = logging.LogRecord("x", 20, "f", 1, "t=%s s=%s h=%s", (
            "a-registered-secret", "whsec_QUJDREVGR0g=", "Bearer abc.def"), sys.exc_info())
    text = formatter.format(record)
    assert "registered-secret" not in text and "QUJD" not in text and "abc.def" not in text and "ValueError" in text


def test_secrets_are_split_out_at_any_depth():
    public, secrets = split_secrets({"world": {"app_token": "a", "url": "u", "list": [{"inbound_secret": "b"}]},
                                     "model_gateway": {"key": "c", "budget": 1}})
    assert secrets == {"world.app_token": "a", "world.list[0].inbound_secret": "b", "model_gateway.key": "c"}
    assert public["world"]["url"] == "u" and public["model_gateway"] == {"key": "[redacted]", "budget": 1}
