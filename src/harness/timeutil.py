"""Two clocks that must never be mixed.

* Real UTC time: authentication, audit records, the ledger and commits.
* Virtual time: the scenario's clock, used only for business decisions.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


@dataclass(frozen=True)
class VirtualTime:
    """A moment on the scenario's clock. It is a separate type so it cannot pass for real time."""

    moment: datetime

    @classmethod
    def parse(cls, value: str) -> VirtualTime:
        moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        # The official format is not published yet. A value with no offset is read as UTC.
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return cls(moment)

    def whole_days_since(self, earlier: VirtualTime) -> int:
        """Calendar days between two moments, so the day of `earlier` is day 0."""
        return (self.moment.date() - earlier.moment.astimezone(self.moment.tzinfo).date()).days
