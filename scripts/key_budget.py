"""What the OpenRouter key may still spend, and the highest cap that the harness may have. Free: reads the key's own page, calls no model.

With --check it fails if HARNESS_PAID_CAP_USD is higher than that. Prints no key."""

import json
import math
import os
import sys
import urllib.error
import urllib.request

from harness.config import MOST_PAID_USD


def read_key(key: str | None) -> dict:
    if not key:
        raise SystemExit("OPENROUTER_API_KEY is not set")
    request = urllib.request.Request("https://openrouter.ai/api/v1/key", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return json.load(reply)["data"]
    except urllib.error.HTTPError as error:
        raise SystemExit(f"OpenRouter answered HTTP {error.code}") from None
    except OSError as error:
        raise SystemExit(f"OpenRouter could not be reached: {type(error).__name__}") from None


def highest_cap(key: dict) -> float:
    """Whole cents, rounded down. No stated limit at the provider: no paid calls."""
    left = key.get("limit_remaining")
    return math.floor(max(0.0, min(MOST_PAID_USD, left)) * 100 + 1e-9) / 100 if isinstance(left, (int, float)) else 0.0


if __name__ == "__main__":
    found = read_key(os.environ.get("OPENROUTER_API_KEY"))
    for name in ("limit", "limit_reset", "usage_weekly", "usage", "limit_remaining"):
        print(f"{name}: {found.get(name)}")
    cap, wanted = highest_cap(found), float(os.environ.get("HARNESS_PAID_CAP_USD") or 0)
    print(f"highest harness cap: {cap:.2f} USD; HARNESS_PAID_CAP_USD is {wanted:.2f}")
    if "--check" in sys.argv and not 0 < wanted <= cap:
        raise SystemExit("STOP: the cap must be above 0 and not above what the key has left")
