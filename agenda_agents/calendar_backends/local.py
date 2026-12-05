"""Local JSON-file calendar: zero setup, deterministic, importable anywhere via .ics."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from ..models import Event
from .base import CalendarBackend


class LocalCalendar(CalendarBackend):
    name = "local-json"

    def __init__(self, path: Path):
        self.path = Path(path)
        self._events: dict[str, Event] = {}
        self._load()

    # -- persistence ---------------------------------------------------------
    def _load(self) -> None:
        if self.path.exists():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._events = {d["id"]: Event.from_dict(d) for d in data.get("events", [])}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"events": [e.to_dict() for e in sorted(self._events.values(), key=lambda e: e.start)]}
        self.path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")

    # -- API -----------------------------------------------------------------
    def list_events(self, start: datetime | None = None, end: datetime | None = None) -> list[Event]:
        evs = [
            e for e in self._events.values()
            if (start is None or e.end > start) and (end is None or e.start < end)
        ]
        return sorted(evs, key=lambda e: (e.start, e.title))

    def create_event(self, event: Event) -> Event:
        self._events[event.id] = event
        self._save()
        return event

    def update_event(self, event: Event) -> Event:
        if event.id not in self._events:
            raise KeyError(f"Event {event.id} not found")
        self._events[event.id] = event
        self._save()
        return event

    def delete_event(self, event_id: str) -> bool:
        existed = self._events.pop(event_id, None) is not None
        if existed:
            self._save()
        return existed
