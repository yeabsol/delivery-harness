"""Keep credentials out of logs, stored orders and evidence."""

from __future__ import annotations

import logging
import re
from typing import Any

MASK = "[redacted]"
_SECRET_KEY = re.compile(r"(token|secret|password|passwd|api_?key|authorization|credential|^key$)", re.I)
_SECRET_VALUE = re.compile(
    r"whsec_[A-Za-z0-9+/=_-]+|swrelay\.[A-Za-z0-9._~+/=-]+|swanpat_[A-Za-z0-9._-]+"
    r"|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{20,}"
    r"|gsk_[A-Za-z0-9]{16,}|AIza[A-Za-z0-9_-]{20,}|sk-[A-Za-z0-9_-]{16,}"
    r"|(?<=Bearer )[^\s\"']+"
)
_known: set[str] = set()


def register_secret(value: str | None) -> None:
    """Remember an exact value that must never be written out."""
    if value and len(value) >= 6:
        _known.add(value)


def redact_text(text: str) -> str:
    for value in sorted(_known, key=len, reverse=True):
        text = text.replace(value, MASK)
    return _SECRET_VALUE.sub(MASK, text)


def split_secrets(value: Any, path: str = "") -> tuple[Any, dict[str, str]]:
    """Return a copy without credentials, and the credentials by dotted path."""
    if isinstance(value, dict):
        public: dict[str, Any] = {}
        found: dict[str, str] = {}
        for key, item in value.items():
            here = f"{path}.{key}" if path else str(key)
            if _SECRET_KEY.search(str(key)) and isinstance(item, str):
                found[here] = item
                public[key] = MASK
            else:
                public[key], inner = split_secrets(item, here)
                found.update(inner)
        return public, found
    if isinstance(value, list):
        items, found = [], {}
        for index, item in enumerate(value):
            clean, inner = split_secrets(item, f"{path}[{index}]")
            items.append(clean)
            found.update(inner)
        return items, found
    return value, {}


class RedactingFormatter(logging.Formatter):
    """Redacts the finished line, so arguments and tracebacks are covered too."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_text(super().format(record))


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    for name in ("httpx", "httpx2", "httpcore", "httpcore2"):
        logging.getLogger(name).setLevel(logging.WARNING)
