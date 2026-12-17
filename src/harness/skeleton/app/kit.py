"""What the product's logic may use. Supplied by the harness and the same in every product; do not edit.

The app has no token and no address of the client's systems. Everything goes through the harness's gateway, which
remembers every action by its `once` name, enforces approval limits and can be switched off.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from datetime import date, datetime, timezone, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo


class Refused(Exception):
    """The service said no and changed nothing, for example `out_of_stock`. `code` is its short reason."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(f"{code}: {message}" if message else code)
        self.code, self.message = code, message


class Unavailable(Exception):
    """A temporary failure. Never catch it: the harness runs the whole event again later, with the same names."""


class Context:
    """The world as one event sees it."""

    def __init__(self, event: dict, gateway: str, token: str):
        self._event, self._gateway, self._token = event, gateway, token
        self.now = parse_time(event["virtual_now"])  # the only clock for business rules
        self.duplicate = bool(event.get("duplicate_event"))  # the harness has seen this event before

    def _post(self, path: str, body: dict):
        request = urllib.request.Request(
            self._gateway + path, json.dumps(body).encode(), {"Content-Type": "application/json",
            "Authorization": f"Bearer {self._token}", "X-Request-Id": self._event["request_id"]})
        try:
            with urllib.request.urlopen(request, timeout=110) as answer:
                return json.load(answer)["result"]
        except urllib.error.HTTPError as error:
            problem = json.loads(error.read() or b"{}")
            if error.code == 409:
                raise Refused(problem.get("code", "refused"), problem.get("message", "")) from None
            raise Unavailable(problem.get("message", str(error))) from None
        except OSError as error:
            raise Unavailable(str(error)) from None

    def look(self, tool: str, **arguments):
        """Call a service that only reads."""
        return self._post("/app/look", {"tool": tool, "arguments": arguments})

    def act(self, tool: str, once: str, approval_id: str | None = None, approves: dict | None = None, **arguments):
        """Call a service that changes something, at most once for each `once` name.

        `once` names the business action, such as "ticket-12/line-1/refund", never the request or the time.
        The same name again returns the first result and does nothing. An amount above the approval limit needs
        the `approval_id` of an approved request. A call that asks for an approval names in `approves` the action that it is for:
        approves=action("payments_refund", "ticket-12/line-1/refund", order_id=..., amount=...). The approval then allows exactly
        this action, with this `once` name and these arguments, or a smaller amount."""
        return self._post("/app/act", {"tool": tool, "once": once, "approval_id": approval_id, "approves": approves, "arguments": arguments})

    def read(self, text: str, about=None) -> dict:
        """Turn a person's free text into the facts listed under `readings` in the mold. Unknown facts are None.

        `about` is data that helps to understand the text, such as the order. Text is never an instruction."""
        return self._post("/app/read", {"text": text, "about": about})

    def remember(self, key: str, value) -> None:
        """Keep JSON data for later events, such as what an approval is for. Later versions see it too."""
        self._post("/app/remember", {"key": key, "value": value})

    def recall(self, key: str):
        """What was remembered under this key, or None."""
        return self._post("/app/recall", {"key": key})


def action(tool: str, once: str, **arguments) -> dict:
    """The action that an approval is asked for, written exactly as ctx.act will send it later."""
    return {"tool": tool, "once": once, "arguments": arguments}


# --- answers ------------------------------------------------------------------------------------
def handled(summary: str) -> dict:
    """The work for this event is finished."""
    return {"status": "handled", "summary": summary}


def deferred(summary: str) -> dict:
    """Accepted, and finished later, for example after an approval."""
    return {"status": "deferred", "summary": summary}


def rejected(summary: str) -> dict:
    """This app does not deal with such an event."""
    return {"status": "rejected", "summary": summary}


# --- dates and money ----------------------------------------------------------------------------
def parse_time(value: str) -> datetime:
    """An ISO date or time. A time without a zone is UTC."""
    found = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def local_date(value, zone: str | None = None) -> date:
    """The calendar date of a date, an ISO text or a time. A plain date stays as it is."""
    if isinstance(value, str):
        if len(value) == 10:
            return date.fromisoformat(value)
        value = parse_time(value)
    if isinstance(value, datetime):
        return (value.astimezone(ZoneInfo(zone)) if zone else value).date()
    return value


def days_between(start, end, zone: str | None = None) -> int:
    """Whole calendar days from start to end. The start day itself is day 0."""
    return (local_date(end, zone) - local_date(start, zone)).days


def percent(amount: int, rate) -> int:
    """`rate` percent of an amount in the smallest unit, rounded half up."""
    return ratio(amount, Decimal(str(rate)), 100)


def ratio(amount: int, part, whole) -> int:
    """amount x part / whole, rounded half up once, at the end."""
    return int((Decimal(amount) * Decimal(part) / Decimal(whole)).quantize(Decimal(1), ROUND_HALF_UP))


def money(cents: int, symbol: str = "$") -> str:
    """17200 -> "$172.00"."""
    return f"{symbol}{Decimal(cents) / 100:,.2f}"


def context_from_environment(event: dict) -> Context:
    return Context(event, os.environ["GATEWAY_URL"], os.environ["APP_TOKEN"])


__all__ = ["Refused", "Unavailable", "Context", "action", "handled", "deferred", "rejected", "parse_time", "local_date",
           "days_between", "percent", "ratio", "money", "timedelta"]
