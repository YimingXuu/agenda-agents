"""OpenAI Agents SDK tools. Each one is a thin wrapper around ``services`` / ``extraction``.

NB: no ``from __future__ import annotations`` here: the SDK inspects the real type hints
to build each tool's JSON schema."""
from agents import RunContextWrapper, function_tool
from pydantic import BaseModel, Field

from . import services as S
from .extraction import extract_source
from .llm import make_client
from .models import AgendaContext

Ctx = RunContextWrapper[AgendaContext]


class ScheduleEntry(BaseModel):
    """One weekly recurring class/activity."""
    title: str = Field(description="Name of the course/activity, e.g. 'Machine Learning (Lecture)'")
    weekday: str = Field(description="Full English weekday: Monday..Sunday")
    start_time: str = Field(description="Start time, 24h HH:MM")
    end_time: str = Field(description="End time, 24h HH:MM (must be after start)")
    location: str = Field(description="Room/location, or empty string")
    category: str = Field(description="One of: lecture, lab, tutorial, seminar, sport, other")
    notes: str = Field(description="Extra remarks, or empty string")
    week_from: int = Field(description="First teaching week (1-based), or 0 for the whole term")
    week_to: int = Field(description="Last teaching week (1-based), or 0 for the whole term")
    date: str = Field(description="For a ONE-OFF dated event: its date YYYY-MM-DD (weekday/week fields are then ignored). Empty string for a weekly recurring entry")


# ------------------------------------------------------------------ Parsing Agent
@function_tool
async def extract_schedule_source(ctx: Ctx, file_path: str, force_vision: bool) -> dict:
    """Read a schedule file (text-PDF, scanned PDF, PNG/JPG screenshot, or TXT) and return its text
    plus 'suggested_entries' pre-parsed from tables when possible.

    Args:
        file_path: Path to the schedule file, e.g. data/sample_schedule.pdf
        force_vision: true to read a PDF as page images with the vision model (use for week-grid timetables whose
            text layer loses the day columns); false normally.
    """
    try:
        cfg = ctx.context.cfg
        return await extract_source(file_path, cfg.vision_model, make_client(cfg), force_vision)
    except Exception as exc:  # return the problem to the agent instead of crashing the run
        return {"status": "error", "message": f"{type(exc).__name__}: {exc}"}


@function_tool
def stage_schedule(ctx: Ctx, entries: list[ScheduleEntry], term_start: str, weeks: int) -> dict:
    """Validate weekly entries, expand them into dated events for the whole term and hold them in
    the staging area. Does NOT write to the calendar.

    Args:
        entries: All weekly entries found in the source.
        term_start: First day of the term as YYYY-MM-DD, or empty string to use the configured default.
        weeks: Number of teaching weeks, or 0 to use the configured default.
    """
    return S.stage_schedule(ctx.context, [e.model_dump() for e in entries], term_start, weeks)


# ------------------------------------------------------------- Conflict Evaluation Agent
@function_tool
def check_staged_events(ctx: Ctx) -> dict:
    """Check the staged (imported, not yet saved) events against the calendar and each other."""
    return S.check_staged(ctx.context)


@function_tool
def check_pending_change(ctx: Ctx) -> dict:
    """Check the pending (proposed, not yet applied) change for overlaps, tight gaps and quiet hours."""
    return S.check_pending(ctx.context)


# ------------------------------------------------------------- Change Management Agent
@function_tool
def find_calendar_events(ctx: Ctx, query: str, weekday: str, date: str) -> dict:
    """Search the calendar for events/series matching a description.

    Args:
        query: Free text, e.g. 'soccer practice'.
        weekday: Optional weekday filter (Monday..Sunday) or empty string.
        date: Optional date filter YYYY-MM-DD or empty string.
    """
    return S.find_events(ctx.context, query, weekday, date)


@function_tool
def propose_change(ctx: Ctx, query: str, action: str, current_weekday: str, scope: str, date: str,
                   new_weekday: str, new_date: str, new_start_time: str, new_end_time: str) -> dict:
    """Create a PENDING change to an event series (nothing is written yet).

    Args:
        query: Which event, free text, e.g. 'soccer practice'.
        action: 'move' or 'delete'.
        current_weekday: Weekday the event currently is on (helps disambiguate) or empty string.
        scope: 'all' = every occurrence, 'from' = occurrences from `date` onwards, 'single' = only the occurrence on `date`.
        date: YYYY-MM-DD for scope 'from'/'single', otherwise empty string.
        new_weekday: Target weekday (moves each occurrence within its own week) or empty string.
        new_date: Target date YYYY-MM-DD (only for scope 'single') or empty string.
        new_start_time: New start HH:MM or empty string to keep the time.
        new_end_time: New end HH:MM or empty string to keep the duration.
    """
    return S.propose_change(ctx.context, query, action, current_weekday, scope, date,
                            new_weekday, new_date, new_start_time, new_end_time)


@function_tool
def cancel_pending_change(ctx: Ctx) -> dict:
    """Discard the pending change without touching the calendar."""
    return S.cancel_pending(ctx.context)


# ------------------------------------------------------- Resolution (collaboration) Agent
@function_tool
def suggest_alternative_slots(ctx: Ctx, max_results: int, weekdays: str, earliest: str, latest: str) -> dict:
    """Find conflict-free alternative slots for the pending move, nearest to what the user wanted first.

    Args:
        max_results: How many options to return (3-6 is good).
        weekdays: Comma separated weekdays to consider, e.g. 'Mon,Tue,Wed,Thu,Fri'.
        earliest: Earliest allowed start HH:MM, or empty string for the default.
        latest: Latest allowed END time HH:MM, or empty string for the default.
    """
    return S.suggest_slots(ctx.context, max_results, weekdays or "Mon,Tue,Wed,Thu,Fri", earliest, latest)


@function_tool
def revise_pending_change(ctx: Ctx, weekday: str, start_time: str, end_time: str, new_date: str) -> dict:
    """Re-target the pending move to the slot the user picked.

    Args:
        weekday: Chosen weekday or empty string.
        start_time: Chosen start HH:MM or empty string.
        end_time: Chosen end HH:MM or empty string to keep the duration.
        new_date: Chosen date YYYY-MM-DD (single occurrence only) or empty string.
    """
    return S.revise_pending_change(ctx.context, weekday, start_time, end_time, new_date)


@function_tool
def suggest_blocker_moves(ctx: Ctx, max_results: int, earliest: str, latest: str, include_fixed: bool) -> dict:
    """Two-sided negotiation: for each event that BLOCKS the pending move, find slots where that blocking event
    could go instead. Personal events (sport/other) are offered by default; university classes only if asked.

    Args:
        max_results: How many alternative slots per blocking event (2-4 is good).
        earliest: Earliest allowed start HH:MM, or empty string for the default.
        latest: Latest allowed END time HH:MM, or empty string for the default.
        include_fixed: true only if the student explicitly wants to consider moving university classes (lecture/lab/tutorial/seminar).
    """
    return S.suggest_blocker_moves(ctx.context, max_results, earliest, latest, include_fixed)


@function_tool
def move_blocking_event(ctx: Ctx, event_query: str, weekday: str, start_time: str, end_time: str) -> dict:
    """Add the chosen move of a BLOCKING event to the pending change, so both events are moved together.

    Args:
        event_query: Which blocking event, e.g. 'soccer practice'.
        weekday: Target weekday (Monday..Friday).
        start_time: Target start HH:MM.
        end_time: Target end HH:MM, or empty string to keep the duration.
    """
    return S.move_blocking_event(ctx.context, event_query, weekday, start_time, end_time)


# -------------------------------------------------------------------- Calendar Agent
@function_tool
def commit_staged_events(ctx: Ctx, allow_conflicts: bool) -> dict:
    """Write the staged import to the calendar (skips events that already exist).

    Args:
        allow_conflicts: true ONLY if the user explicitly approved saving despite hard conflicts.
    """
    return S.commit_staged(ctx.context, allow_conflicts)


@function_tool
def commit_pending_change(ctx: Ctx, allow_conflicts: bool) -> dict:
    """Apply the pending change to the calendar via the calendar API.

    Args:
        allow_conflicts: true ONLY if the user explicitly approved applying despite hard conflicts.
    """
    return S.commit_pending(ctx.context, allow_conflicts)


@function_tool
def export_calendar_ics(ctx: Ctx, filename: str) -> dict:
    """Export the whole calendar to an .ics file (importable in Google Calendar / iCloud / Outlook).

    Args:
        filename: File name such as 'agenda.ics'.
    """
    return S.export_ics(ctx.context, filename or "agenda.ics")


# ------------------------------------------------------------ read-only (several agents)
@function_tool
def list_events(ctx: Ctx, from_date: str, to_date: str, query: str) -> dict:
    """List events in a date range and/or matching a text query.

    Args:
        from_date: YYYY-MM-DD or empty string.
        to_date: YYYY-MM-DD or empty string (defaults to from_date).
        query: Free-text filter or empty string.
    """
    return S.list_events(ctx.context, from_date, to_date, query)


@function_tool
def calendar_overview(ctx: Ctx) -> dict:
    """Compact weekly overview of everything in the calendar (one line per recurring series)."""
    return S.calendar_overview(ctx.context)
