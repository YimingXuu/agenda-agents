"""Google Calendar backend (optional).

Setup (one time):
  1. pip install -r requirements-google.txt
  2. Google Cloud Console -> enable "Google Calendar API" -> OAuth client ID
     (type: Desktop app) -> download as ``credentials.json`` into the project root.
  3. Set CALENDAR_BACKEND=google in .env. The first run opens a browser for consent
     and stores ``token.json``.

Only events created by this app are touched: every event carries the private
extended property ``agenda_managed=1`` and we filter on it.
"""
from __future__ import annotations

from datetime import datetime

from ..models import Event
from .base import CalendarBackend

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]


class GoogleCalendar(CalendarBackend):
    name = "google-calendar"

    def __init__(self, credentials_file, token_file, calendar_id: str = "primary", tz: str = "Europe/Brussels"):
        try:
            from google.auth.transport.requests import Request
            from google.oauth2.credentials import Credentials
            from google_auth_oauthlib.flow import InstalledAppFlow
            from googleapiclient.discovery import build
        except ImportError as exc:  # pragma: no cover
            raise RuntimeError("Google backend needs: pip install -r requirements-google.txt") from exc

        creds = None
        if token_file.exists():
            creds = Credentials.from_authorized_user_file(str(token_file), SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                if not credentials_file.exists():
                    raise FileNotFoundError(f"Missing {credentials_file}. See docs / google.py header.")
                flow = InstalledAppFlow.from_client_secrets_file(str(credentials_file), SCOPES)
                creds = flow.run_local_server(port=0)
            token_file.write_text(creds.to_json())
        self.service = build("calendar", "v3", credentials=creds, cache_discovery=False)
        self.calendar_id = calendar_id
        self.tz = tz

    # -- mapping -------------------------------------------------------------
    def _to_body(self, e: Event) -> dict:
        return {
            "summary": e.title,
            "location": e.location,
            "description": e.notes,
            "start": {"dateTime": e.start.isoformat(), "timeZone": self.tz},
            "end": {"dateTime": e.end.isoformat(), "timeZone": self.tz},
            "extendedProperties": {"private": {
                "agenda_managed": "1", "series_id": e.series_id, "category": e.category}},
        }

    @staticmethod
    def _from_item(item: dict) -> Event:
        priv = item.get("extendedProperties", {}).get("private", {})
        return Event(
            id=item["id"], series_id=priv.get("series_id", item["id"]),
            title=item.get("summary", "(no title)"),
            start=datetime.fromisoformat(item["start"]["dateTime"]),
            end=datetime.fromisoformat(item["end"]["dateTime"]),
            location=item.get("location", ""), category=priv.get("category", "other"),
            notes=item.get("description", ""),
        )

    # -- API -----------------------------------------------------------------
    def list_events(self, start: datetime | None = None, end: datetime | None = None) -> list[Event]:
        events, token = [], None
        while True:
            resp = self.service.events().list(
                calendarId=self.calendar_id, privateExtendedProperty="agenda_managed=1",
                timeMin=start.isoformat() if start else None, timeMax=end.isoformat() if end else None,
                singleEvents=True, orderBy="startTime", maxResults=250, pageToken=token,
            ).execute()
            events += [self._from_item(i) for i in resp.get("items", []) if "dateTime" in i.get("start", {})]
            token = resp.get("nextPageToken")
            if not token:
                return sorted(events, key=lambda e: (e.start, e.title))

    def create_event(self, event: Event) -> Event:
        body = self._to_body(event)
        body["id"] = event.id  # custom id: lowercase hex is valid for Google
        self.service.events().insert(calendarId=self.calendar_id, body=body).execute()
        return event

    def update_event(self, event: Event) -> Event:
        self.service.events().update(calendarId=self.calendar_id, eventId=event.id,
                                     body=self._to_body(event)).execute()
        return event

    def delete_event(self, event_id: str) -> bool:
        self.service.events().delete(calendarId=self.calendar_id, eventId=event_id).execute()
        return True
