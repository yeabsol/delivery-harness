"""Settings, read only from the environment. Nothing here is specific to a client."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .redact import register_secret


MOST_PAID_USD = 3.0  # coordinator decision of 19 December 2026, 19:00 EAT, for run 2 in total


def _optional(env: Mapping[str, str], name: str) -> str | None:
    return env.get(name, "").strip() or None


def _origins(text: str) -> frozenset[str]:
    """Comma-separated web origins: scheme, host and port, without a path and without wildcards."""
    found = frozenset(part.strip().lower().removesuffix("/") for part in text.split(",") if part.strip())
    for origin in found:
        if not re.fullmatch(r"https?://[a-z0-9.\-]+(:[0-9]{1,5})?", origin):
            raise ValueError(f"HARNESS_ALLOWED_ORIGINS holds {origin!r}, which is not a web origin")
    return found


@dataclass(frozen=True)
class Settings:
    port: int = 8080
    workdir: Path = Path("data")
    name: str = "verified-delivery-harness"
    repo_url: str = ""
    log_level: str = "INFO"
    deliver_deadline_s: float = 60.0
    # The secret may come from a file, so it can be added after registration without a restart.
    registration_secret: str | None = field(default=None, repr=False)
    registration_secret_file: Path | None = None
    allowed_origins: frozenset[str] = frozenset()  # empty: no browser page may call the front door
    # Relay: the harness connects out to Sim Hours. Like the secret above, the key may be added later.
    relay_url: str = "https://simhours.10academy.org/api/mcp/relay"
    relay_key: str | None = field(default=None, repr=False)
    relay_key_file: Path | None = None
    git_remote: str | None = field(default=None, repr=False)
    github_owner: str | None = None
    github_token: str | None = field(default=None, repr=False)
    model_openai_base_url: str | None = None
    model_anthropic_base_url: str | None = None
    model_api_key: str | None = field(default=None, repr=False)
    budget_usd: float | None = None
    paid_cap_usd: float | None = None  # all paid calls of this harness together; without it no paid model is ever asked
    gemini_api_key: str | None = field(default=None, repr=False)
    groq_api_key: str | None = field(default=None, repr=False)
    openrouter_api_key: str | None = field(default=None, repr=False)
    builder_model: str | None = None
    examiner_model: str | None = None
    pipeline: bool = False  # build and run products; needs models and a home for repositories
    interim_direct: bool = False  # isolated Wednesday fallback
    local_world: bool = False  # rehearsals only: accept a world on this machine without https
    recordings: Path | None = None  # rehearsals only: use model answers kept here again

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        secret_file = _optional(env, "HARNESS_REGISTRATION_SECRET_FILE")
        budget = _optional(env, "SIMHOURS_BUDGET_USD")
        relay_key_file = _optional(env, "HARNESS_RELAY_KEY_FILE")
        cap = _optional(env, "HARNESS_PAID_CAP_USD")
        settings = cls(
            port=int(env.get("PORT") or 8080),
            workdir=Path(env.get("SIMHOURS_WORKDIR") or "data"),
            name=env.get("HARNESS_NAME") or cls.name,
            repo_url=env.get("HARNESS_REPO_URL") or "",
            log_level=env.get("HARNESS_LOG_LEVEL") or "INFO",
            deliver_deadline_s=float(env.get("HARNESS_DELIVER_DEADLINE_S") or 60),
            registration_secret=_optional(env, "HARNESS_REGISTRATION_SECRET"),
            registration_secret_file=Path(secret_file) if secret_file else None,
            allowed_origins=_origins(env.get("HARNESS_ALLOWED_ORIGINS") or ""),
            relay_url=env.get("HARNESS_RELAY_URL") or cls.relay_url,
            relay_key=_optional(env, "SIMHOURS_RELAY_KEY"),
            relay_key_file=Path(relay_key_file) if relay_key_file else None,
            git_remote=_optional(env, "SIMHOURS_GIT_REMOTE"),
            github_owner=_optional(env, "HARNESS_GITHUB_OWNER"),
            github_token=_optional(env, "HARNESS_GITHUB_TOKEN"),
            model_openai_base_url=_optional(env, "SIMHOURS_MODEL_OPENAI_BASE_URL"),
            model_anthropic_base_url=_optional(env, "SIMHOURS_MODEL_ANTHROPIC_BASE_URL"),
            model_api_key=_optional(env, "SIMHOURS_MODEL_API_KEY"),
            budget_usd=float(budget) if budget else None,
            paid_cap_usd=float(cap) if cap else None,
            gemini_api_key=_optional(env, "GEMINI_API_KEY"),
            groq_api_key=_optional(env, "GROQ_API_KEY"),
            openrouter_api_key=_optional(env, "OPENROUTER_API_KEY"),
            builder_model=_optional(env, "HARNESS_BUILDER_MODEL"),
            examiner_model=_optional(env, "HARNESS_EXAMINER_MODEL"),
            pipeline=env.get("HARNESS_PIPELINE") == "1",
            interim_direct=env.get("HARNESS_INTERIM_DIRECT") == "1",
            recordings=Path(env["HARNESS_MODEL_RECORDINGS"]) if _optional(env, "HARNESS_MODEL_RECORDINGS") else None,
        )
        if settings.deliver_deadline_s <= 0:
            raise ValueError("HARNESS_DELIVER_DEADLINE_S must be positive")
        if settings.paid_cap_usd is not None and not 0 <= settings.paid_cap_usd <= MOST_PAID_USD:
            raise ValueError(f"HARNESS_PAID_CAP_USD must be from 0 to {MOST_PAID_USD:g}")
        if not re.match(r"https://|http://127\.0\.0\.1:", settings.relay_url):
            raise ValueError("HARNESS_RELAY_URL must use https, because the key travels with every call")
        for secret in (
            settings.registration_secret, settings.relay_key, settings.github_token, settings.model_api_key,
            settings.gemini_api_key, settings.groq_api_key, settings.openrouter_api_key,
        ):
            register_secret(secret)
        return settings

    def current_registration_secret(self) -> str | None:
        return _current(self.registration_secret, self.registration_secret_file)

    def current_relay_key(self) -> str | None:
        return _current(self.relay_key, self.relay_key_file)


def _current(value: str | None, file: Path | None) -> str | None:
    """Read at each use, so a credential can be added or replaced while the harness runs."""
    if value or not file:
        return value
    try:
        value = file.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    register_secret(value)
    return value or None
