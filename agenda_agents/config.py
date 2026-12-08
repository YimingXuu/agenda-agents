"""Central configuration, loaded from environment variables / .env."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent

# Hard "quiet hours": events outside this window are flagged as a soft conflict.
EARLIEST_START = "07:00"
LATEST_END = "22:00"


def next_monday(d: date) -> date:
    """The Monday on or after ``d``."""
    return d + timedelta(days=(7 - d.weekday()) % 7)


@dataclass
class Config:
    openai_model: str = "gpt-4.1-mini"
    vision_model: str = "gpt-4.1-mini"
    calendar_backend: str = "local"            # "local" | "google"
    timezone: str = "Europe/Brussels"
    term_start: date | None = None             # first Monday of the term
    term_weeks: int = 12
    store_path: Path = ROOT / ".agenda" / "calendar.json"
    export_dir: Path = ROOT / "exports"
    min_gap_minutes: int = 10                  # smaller gaps => "tight gap" warning
    day_start: str = "08:00"                   # earliest slot the Resolution Agent proposes
    day_end: str = "21:00"                     # latest end the Resolution Agent proposes
    today: date = field(default_factory=date.today)
    google_credentials: Path = ROOT / "credentials.json"
    google_token: Path = ROOT / "token.json"
    google_calendar_id: str = "primary"
    # Azure OpenAI (used instead of api.openai.com when key + endpoint are set)
    azure_api_key: str = ""
    azure_endpoint: str = ""
    azure_api_version: str = "2024-12-01-preview"

    @property
    def use_azure(self) -> bool:
        return bool(self.azure_api_key and self.azure_endpoint)

    def __post_init__(self) -> None:
        if self.term_start is None:
            self.term_start = next_monday(self.today)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv(ROOT / ".env")
        env = os.environ.get
        raw_start = (env("TERM_START") or "").strip()
        # With Azure, the "model" is the DEPLOYMENT name.
        model = (env("OPENAI_DEPLOYMENT_NAME") or env("OPENAI_MODEL_NAME")
                 or env("OPENAI_MODEL") or "gpt-4.1-mini")
        return cls(
            openai_model=model,
            vision_model=env("VISION_MODEL") or model,
            azure_api_key=(env("AZURE_OPENAI_API_KEY") or "").strip(),
            azure_endpoint=(env("AZURE_OPENAI_ENDPOINT") or "").strip(),
            azure_api_version=env("OPENAI_VERSION_NAME") or "2024-12-01-preview",
            calendar_backend=(env("CALENDAR_BACKEND") or "local").lower(),
            timezone=env("TIMEZONE") or "Europe/Brussels",
            term_start=date.fromisoformat(raw_start) if raw_start else None,
            term_weeks=int(env("TERM_WEEKS") or 12),
            google_credentials=ROOT / (env("GOOGLE_CREDENTIALS_FILE") or "credentials.json"),
            google_token=ROOT / (env("GOOGLE_TOKEN_FILE") or "token.json"),
            google_calendar_id=env("GOOGLE_CALENDAR_ID") or "primary",
        )
