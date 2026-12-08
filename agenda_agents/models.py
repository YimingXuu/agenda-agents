"""Plain data models + small time helpers (no I/O, no LLM)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Any

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def weekday_index(name: str) -> int:
    """'Wed', 'wednesday', 'WEDNESDAY' -> 2. Raises ValueError if unknown."""
    key = (name or "").strip().lower()[:3]
    for i, w in enumerate(WEEKDAYS):
        if key and w.lower()[:3] == key:
            return i
    raise ValueError(f"Unknown weekday: {name!r}. Use Monday..Sunday.")


def parse_hhmm(value: str) -> time:
    """'9:00', '09:00', '9h30', '9.30' -> time(9, 0) / time(9, 30)."""
    v = (value or "").strip().lower().replace("h", ":").replace(".", ":")
    if v.endswith(":"):
        v += "00"
    try:
        parts = v.split(":")
        return time(int(parts[0]), int(parts[1]) if len(parts) > 1 and parts[1] else 0)
    except (ValueError, IndexError):
        raise ValueError(f"Invalid time {value!r}. Use HH:MM (24h).") from None


def parse_date(value: str) -> date:
    try:
        return date.fromisoformat((value or "").strip())
    except ValueError:
        raise ValueError(f"Invalid date {value!r}. Use YYYY-MM-DD.") from None


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def new_id() -> str:
    # 32 hex chars: valid as a Google Calendar event id too (chars 0-9a-v).
    return uuid.uuid4().hex


@dataclass
class Event:
    id: str
    series_id: str
    title: str
    start: datetime          # timezone-aware
    end: datetime            # timezone-aware
    location: str = ""
    category: str = "other"  # lecture | lab | tutorial | seminar | sport | other
    notes: str = ""

    def copy(self, **changes: Any) -> "Event":
        return replace(self, **changes)

    @property
    def day(self) -> date:
        return self.start.date()

    @property
    def duration(self) -> timedelta:
        return self.end - self.start

    def label(self) -> str:
        return f"{self.title} ({self.start:%a %Y-%m-%d} {self.start:%H:%M}-{self.end:%H:%M})"

    def slot(self) -> str:
        return f"{self.start:%a} {self.start:%H:%M}-{self.end:%H:%M}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "series_id": self.series_id, "title": self.title,
            "start": self.start.isoformat(), "end": self.end.isoformat(),
            "location": self.location, "category": self.category, "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Event":
        return cls(
            id=d["id"], series_id=d.get("series_id") or d["id"], title=d["title"],
            start=datetime.fromisoformat(d["start"]), end=datetime.fromisoformat(d["end"]),
            location=d.get("location", ""), category=d.get("category", "other"),
            notes=d.get("notes", ""),
        )


@dataclass
class Change:
    """One occurrence going from ``before`` to ``after`` (``after=None`` => delete)."""
    before: Event
    after: Event | None
    role: str = "primary"   # "primary" = what the student asked for | "blocker" = a conflicting event moved out of the way


@dataclass
class PendingChange:
    """A proposed (not yet applied) modification of the calendar."""
    description: str
    changes: list[Change]
    wish_weekday: int | None = None   # what the user asked for (used to rank alternatives)
    wish_start: time | None = None
    action: str = "move"              # move | delete


@dataclass
class AgendaContext:
    """Shared state handed to every agent/tool through the SDK run context."""
    cfg: Any
    backend: Any
    staged: list[Event] = field(default_factory=list)
    pending: PendingChange | None = None
