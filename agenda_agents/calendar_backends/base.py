"""Calendar backend interface. Agents never talk to a calendar directly:
they go through the tools, which go through this interface."""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from ..models import Event


class CalendarBackend(ABC):
    name = "abstract"

    @abstractmethod
    def list_events(self, start: datetime | None = None, end: datetime | None = None) -> list[Event]:
        """All managed events (optionally within [start, end)), sorted by start."""

    @abstractmethod
    def create_event(self, event: Event) -> Event: ...

    @abstractmethod
    def update_event(self, event: Event) -> Event: ...

    @abstractmethod
    def delete_event(self, event_id: str) -> bool: ...

    def clear(self) -> None:
        for e in self.list_events():
            self.delete_event(e.id)
