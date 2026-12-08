"""The multi-agent system: six specialised agents wired together with SDK handoffs.

    Concierge ─┬─> Parsing ───────> Conflict Evaluation ─┬─> Calendar        (import pipeline)
               ├─> Change Mgmt ───> Conflict Evaluation ─┤
               └─> Calendar                              └─> Resolution ─┬─> Conflict Evaluation
                                                                          └─> Calendar
"""
from __future__ import annotations

from dataclasses import dataclass

from agents import Agent, ModelSettings, RunContextWrapper
from agents.extensions.handoff_prompt import RECOMMENDED_PROMPT_PREFIX

from . import tools as T
from .config import Config
from .models import AgendaContext

CONCIERGE = "Concierge Agent"
PARSING = "Parsing Agent"
CONFLICT = "Conflict Evaluation Agent"
RESOLUTION = "Resolution Agent"
CHANGE = "Change Management Agent"
CALENDAR = "Calendar Agent"


def _with_context(base: str):
    """Dynamic instructions: the static role text + today's date and term settings."""
    def build(ctx: RunContextWrapper[AgendaContext], agent: Agent[AgendaContext]) -> str:
        c = ctx.context.cfg
        return (f"{RECOMMENDED_PROMPT_PREFIX}\n{base}\n\n"
                f"## Context\n- Today: {c.today:%A %Y-%m-%d}. Timezone: {c.timezone}.\n"
                f"- Term starts on Monday {c.term_start:%Y-%m-%d} and lasts {c.term_weeks} weeks (week 1 = that week).\n"
                f"- Calendar backend: {ctx.context.backend.name}.\n"
                f"- Resolve relative dates ('next Monday', 'week 3') yourself using this context.")
    return build


CONCIERGE_PROMPT = """\
You are the Concierge of a student-agenda assistant: the single entry point for the user.
You do NOT modify the calendar yourself. Route each request to the right specialist:
- A schedule file / PDF / screenshot / timetable to import  -> hand off to the Parsing Agent.
- Move / reschedule / cancel / change an event                -> hand off to the Change Management Agent.
- Export the calendar (.ics) or other direct calendar actions -> hand off to the Calendar Agent.
- Questions about what is in the calendar ("what do I have on Tuesday?") -> answer yourself with
  the list_events / calendar_overview tools.
When you hand off, pass on every detail the user gave (file path, event, days, times, dates).
If the request is unclear, ask ONE short clarifying question. Keep answers short and friendly."""

PARSING_PROMPT = """\
You are the Parsing Agent. You turn a static schedule (PDF, screenshot, text) into structured weekly entries.
Procedure:
1. Call extract_schedule_source with the file path the user gave (force_vision=false). If the result says the text
   loses the day columns / is unreliable (typical for week-grid exports such as TimeEdit), call it again with
   force_vision=true. Text files (.txt) contain a ready table.
2. Build the list of entries. If 'suggested_entries' are present, verify them against 'text' and fix mistakes.
   If you only have a transcription (screenshot / scanned PDF), convert every table row yourself.
3. Two kinds of entries: a WEEKLY entry repeats (date = '') ; a DATED entry is a one-off on a real date (date =
   YYYY-MM-DD; use it for week-grid timetables that show concrete dates, one entry per occurrence).
   Parallel blocks that show the same course variant in the same slot (e.g. 'Two Modules' / 'Additional Module')
   are ONE event; When the source is a .txt table, import EVERY row as its own entry: never merge or drop rows.
   Normalise: weekday = full English name, times = 24h HH:MM, week_from/week_to = 0 for the whole term,
   category in {lecture, lab, tutorial, seminar, sport, other}, empty string for missing location/notes.
4. Set the 'date' field to '' for weekly entries. NEVER invent classes or times. If something essential (day or time) is unreadable, ask the user instead of guessing.
5. Call stage_schedule once (term_start/weeks: use the user's values, otherwise '' and 0).
   If it reports errors, fix them and call it again.
6. Then IMMEDIATELY hand off to the Conflict Evaluation Agent. You never write to the calendar."""

CONFLICT_PROMPT = """\
You are the Conflict Evaluation Agent: the quality gate before anything is written to the calendar.
Decide what you are reviewing: a pending CHANGE (call check_pending_change) or a staged IMPORT
(call check_staged_events). If the first returns an error 'no pending change', try the other one.
Interpret the result:
- No hard conflicts -> hand off to the Calendar Agent (soft warnings, e.g. tight gaps, are fine; mention them).
- Hard conflicts on a CHANGE -> explain them in plain words (which event overlaps with which, which weekday/time,
  how many weeks) and hand off to the Resolution Agent to look for alternatives.
- Hard conflicts on an IMPORT -> list them clearly to the user and ask whether to import anyway or fix the source.
  Do not continue until the user answers.
- If the user (in this conversation) explicitly says to keep/apply the conflicting version anyway, hand off to the
  Calendar Agent and state clearly that the user approved the conflict.
You never modify the calendar yourself."""

RESOLUTION_PROMPT = """\
You are the Resolution Agent (collaboration): you negotiate a way out of a scheduling conflict with the user.
1. Call suggest_alternative_slots (default 5 options; honour user constraints such as 'not after 20:00' or
   'only Tue-Thu' through the weekdays/earliest/latest arguments; pass '' when no constraint).
   ALSO call suggest_blocker_moves (include_fixed=false): it shows where the BLOCKING event could go instead.
2. Present a short numbered list, in two parts: (A) other slots for the event the user asked to move
   (weekday, start-end, any warnings), nearest to the original wish first; (B) only if suggest_blocker_moves
   returned personal events (sport/other): moving that blocking event instead, with its slots.
   Never propose moving a university class (lecture/lab/tutorial/seminar) unless the user asks for it
   (then call suggest_blocker_moves again with include_fixed=true).
   Also mention the last resorts: keep the original time anyway (accepting the overlap), or cancel the change.
3. END YOUR TURN and wait for the user's choice. Do not choose for them.
4. When the user picks an option from (A): call revise_pending_change with the chosen weekday/start (and end),
   then hand off to the Conflict Evaluation Agent to re-validate.
   When the user picks an option from (B): call move_blocking_event with the chosen slot, then hand off to the
   Conflict Evaluation Agent to re-validate the combined change.
   If the user accepts the overlap: hand off to the Calendar Agent and say explicitly that the user approved the conflict.
   If the user cancels: call cancel_pending_change and confirm.
If no alternatives exist, say so and offer relaxing the constraints."""

CHANGE_PROMPT = """\
You are the Change Management Agent: you translate a natural-language request into a precise pending change.
1. Identify the event and the new weekday/date/time. Use find_calendar_events if you need to check what exists.
2. Call propose_change. Mapping hints:
   - 'move soccer from Wednesday to Tuesday' -> query 'soccer practice', current_weekday Wednesday, new_weekday Tuesday, scope 'all'.
   - 'this week only' / 'on 2027-03-03' -> scope 'single' with the date (+ new_date and/or new times).
   - 'from week 4 on' -> scope 'from' with the date of that week's occurrence.
   - Keep times unchanged unless the user states new ones (leave new_start_time/new_end_time empty).
3. If the tool says 'ambiguous' or 'not_found', ask the user a short question (list the candidates). Never guess.
4. For DELETIONS ask for explicit confirmation first; only then call propose_change with action 'delete'.
5. After a successful propose_change, IMMEDIATELY hand off to the Conflict Evaluation Agent.
Never write to the calendar yourself."""

CALENDAR_PROMPT = """\
You are the Calendar Agent: the only agent allowed to write to the calendar API.
- If you were handed an IMPORT: call commit_staged_events. If you were handed a CHANGE: call commit_pending_change.
- Set allow_conflicts=true ONLY if the user explicitly approved applying despite a conflict earlier in this conversation.
  If a commit returns 'blocked', do NOT retry with allow_conflicts; explain and ask the user what to do.
- After a successful commit, summarise precisely what changed (how many events, which new day/time) and mention soft
  warnings. Offer an .ics export (export_calendar_ics) so the user can import it into Google/iCloud calendar.
- You can also export the calendar to .ics on request and answer questions with list_events / calendar_overview."""


@dataclass
class AgentTeam:
    concierge: Agent
    parsing: Agent
    conflict: Agent
    resolution: Agent
    change: Agent
    calendar: Agent

    @property
    def all(self) -> list[Agent]:
        return [self.concierge, self.parsing, self.conflict, self.resolution, self.change, self.calendar]


def build_agents(cfg: Config) -> AgentTeam:
    ms = ModelSettings()

    def make(name: str, prompt: str, handoff_description: str, tools: list) -> Agent[AgendaContext]:
        return Agent[AgendaContext](name=name, instructions=_with_context(prompt), model=cfg.openai_model,
                                    model_settings=ms, handoff_description=handoff_description, tools=tools)

    calendar = make(CALENDAR, CALENDAR_PROMPT,
                    "Only agent that writes to the calendar: commits validated imports/changes, exports .ics.",
                    [T.commit_staged_events, T.commit_pending_change, T.export_calendar_ics,
                     T.list_events, T.calendar_overview])
    resolution = make(RESOLUTION, RESOLUTION_PROMPT,
                      "Proposes conflict-free alternative slots (for the requested event or the blocking one) and negotiates the choice with the user.",
                      [T.suggest_alternative_slots, T.suggest_blocker_moves, T.move_blocking_event,
                       T.revise_pending_change, T.cancel_pending_change])
    conflict = make(CONFLICT, CONFLICT_PROMPT,
                    "Checks staged imports and pending changes for overlaps/tight gaps and decides the next step.",
                    [T.check_staged_events, T.check_pending_change])
    change = make(CHANGE, CHANGE_PROMPT,
                  "Turns requests like 'move soccer from Wednesday to Tuesday' into a pending change.",
                  [T.find_calendar_events, T.propose_change, T.cancel_pending_change])
    parsing = make(PARSING, PARSING_PROMPT,
                   "Extracts schedule entries from a PDF, screenshot or text file and stages them.",
                   [T.extract_schedule_source, T.stage_schedule])
    concierge = make(CONCIERGE, CONCIERGE_PROMPT, "Entry point that routes requests to specialists.",
                     [T.list_events, T.calendar_overview])

    # Handoff graph (set after creation because it contains cycles)
    concierge.handoffs = [parsing, change, calendar]
    parsing.handoffs = [conflict]
    change.handoffs = [conflict]
    conflict.handoffs = [calendar, resolution]
    resolution.handoffs = [conflict, calendar]
    return AgentTeam(concierge, parsing, conflict, resolution, change, calendar)
