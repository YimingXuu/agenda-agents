"""Minimal RFC 5545 (.ics) writer so the calendar can be imported into
Google Calendar, iCloud/Apple Calendar or Outlook."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .models import Event


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def events_to_ics(events: list[Event]) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//agenda-agents//EN", "CALSCALE:GREGORIAN"]
    for e in events:
        lines += [
            "BEGIN:VEVENT", f"UID:{e.id}@agenda-agents", f"DTSTAMP:{stamp}",
            f"DTSTART:{_utc(e.start)}", f"DTEND:{_utc(e.end)}", f"SUMMARY:{_esc(e.title)}",
        ]
        if e.location:
            lines.append(f"LOCATION:{_esc(e.location)}")
        if e.notes:
            lines.append(f"DESCRIPTION:{_esc(e.notes)}")
        lines += [f"CATEGORIES:{_esc(e.category)}", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def write_ics(events: list[Event], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(events_to_ics(events), encoding="utf-8", newline="")
    return path
