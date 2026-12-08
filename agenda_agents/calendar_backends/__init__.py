from __future__ import annotations

from ..config import Config
from .base import CalendarBackend
from .local import LocalCalendar


def make_backend(cfg: Config) -> CalendarBackend:
    if cfg.calendar_backend == "google":
        from .google import GoogleCalendar
        return GoogleCalendar(cfg.google_credentials, cfg.google_token, cfg.google_calendar_id, cfg.timezone)
    return LocalCalendar(cfg.store_path)


__all__ = ["CalendarBackend", "LocalCalendar", "make_backend"]
