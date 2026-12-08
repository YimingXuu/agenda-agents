"""Business logic behind the agent tools. Pure Python: no LLM calls, fully unit-testable.

Every function takes the shared :class:`AgendaContext` and returns a JSON-serialisable
``dict`` that the calling agent reads. Errors are returned as ``{"status": "error", ...}``
(not raised) so the agent can recover or ask the user."""
from __future__ import annotations

import difflib
import re
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

from .conflicts import detect_conflicts
from .ics import write_ics
from .models import (WEEKDAYS, AgendaContext, Change, Event, PendingChange, monday_of, new_id,
                     parse_date, parse_hhmm, weekday_index)


def _err(message: str, **extra: Any) -> dict[str, Any]:
    return {"status": "error", "message": message, **extra}


def _at(d: date, t: time, tz) -> datetime:
    return datetime.combine(d, t, tzinfo=tz)


def _key(e: Event) -> tuple:
    return (e.title.strip().lower(), e.start, e.end)


# ======================================================================================
# 1. Import pipeline  (Parsing Agent -> Conflict Evaluation Agent -> Calendar Agent)
# ======================================================================================
def stage_schedule(ctx: AgendaContext, entries: list[dict[str, Any]], term_start: str = "",
                   weeks: int = 0) -> dict[str, Any]:
    """Expand weekly entries into concrete dated events and hold them in the staging area."""
    cfg = ctx.cfg
    start = monday_of(parse_date(term_start)) if term_start else monday_of(cfg.term_start)
    n_weeks = weeks or cfg.term_weeks
    events: list[Event] = []
    errors: list[str] = []
    series_lines: list[str] = []
    for i, ent in enumerate(entries, 1):
        try:
            title = str(ent["title"]).strip()
            date_str = str(ent.get("date") or "").strip()
            one_off = parse_date(date_str) if date_str else None      # dated (one-off) entry
            wd = one_off.weekday() if one_off else weekday_index(ent["weekday"])
            t0, t1 = parse_hhmm(ent["start_time"]), parse_hhmm(ent["end_time"])
            if not title:
                raise ValueError("empty title")
            if t1 <= t0:
                raise ValueError(f"end {ent['end_time']} is not after start {ent['start_time']}")
        except (KeyError, ValueError) as exc:
            errors.append(f"entry {i} skipped: {exc}")
            continue
        if one_off:
            days = [one_off]
            span = f"on {one_off:%Y-%m-%d}"
        else:
            w_from = max(int(ent.get("week_from") or 1), 1)
            w_to = min(int(ent.get("week_to") or n_weeks), n_weeks)
            days = [start + timedelta(weeks=w, days=wd) for w in range(w_from - 1, w_to)]
            span = f"weeks {w_from}-{w_to}"
        sid = new_id()
        for day in days:
            events.append(Event(
                id=new_id(), series_id=sid, title=title, start=_at(day, t0, cfg.tz), end=_at(day, t1, cfg.tz),
                location=str(ent.get("location", "") or ""), category=str(ent.get("category", "other") or "other"),
                notes=str(ent.get("notes", "") or "")))
        series_lines.append(f"{WEEKDAYS[wd]} {t0:%H:%M}-{t1:%H:%M} | {title} | {ent.get('location', '')} | {span} ({len(days)}x)")
    ctx.staged = events
    return {
        "status": "ok" if events else "error",
        "staged_occurrences": len(events), "staged_series": len(series_lines),
        "term_start": f"{start:%Y-%m-%d}", "weeks": n_weeks, "series": series_lines, "errors": errors,
        "next_step": "Hand off to the Conflict Evaluation Agent to check the staged events.",
    }


def check_staged(ctx: AgendaContext) -> dict[str, Any]:
    if not ctx.staged:
        return _err("Nothing is staged. Import a schedule first.")
    existing = ctx.backend.list_events()
    existing_keys = {_key(e) for e in existing}
    fresh = [e for e in ctx.staged if _key(e) not in existing_keys]
    result = detect_conflicts(fresh, existing + fresh, ctx.cfg)
    result.update(status="ok", new_occurrences=len(fresh), duplicates_already_in_calendar=len(ctx.staged) - len(fresh))
    return result


def commit_staged(ctx: AgendaContext, allow_conflicts: bool = False) -> dict[str, Any]:
    check = check_staged(ctx)
    if check["status"] != "ok":
        return check
    if check["has_hard_conflicts"] and not allow_conflicts:
        return {"status": "blocked", "message": "Hard conflicts exist. Ask the user to decide, or set "
                "allow_conflicts=true only after explicit user approval.", "conflicts": check["conflicts"]}
    existing_keys = {_key(e) for e in ctx.backend.list_events()}
    created = 0
    for e in ctx.staged:
        if _key(e) not in existing_keys:
            ctx.backend.create_event(e)
            created += 1
    skipped = len(ctx.staged) - created
    ctx.staged = []
    return {"status": "ok", "created": created, "skipped_duplicates": skipped,
            "soft_warnings": [c for c in check["conflicts"] if c["severity"] == "soft"][:5]}


# ======================================================================================
# 2. Change pipeline (Change Management -> Conflict Evaluation -> Resolution -> Calendar)
# ======================================================================================
def _tokens(s: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", s.lower()) if t not in {"the", "a", "my", "class", "session"}]


def _filter(evs: list[Event], query: str) -> list[Event]:
    """Events matching a free-text query: all query words must appear in title/category/location.
    Only if nothing matches that way, fall back to fuzzy title similarity (typos)."""
    toks = _tokens(query)
    strict = [e for e in evs if toks and all(t in f"{e.title} {e.category} {e.location}".lower() for t in toks)]
    if strict:
        return strict
    return [e for e in evs if difflib.SequenceMatcher(None, query.lower(), e.title.lower()).ratio() >= 0.75]


def _series_summary(evs: list[Event]) -> dict[str, Any]:
    first, last = evs[0], evs[-1]
    return {"series_id": first.series_id, "title": first.title, "slot": first.slot(), "location": first.location,
            "occurrences": len(evs), "first_date": f"{first.start:%Y-%m-%d}", "last_date": f"{last.start:%Y-%m-%d}"}


def find_events(ctx: AgendaContext, query: str, weekday: str = "", date_: str = "") -> dict[str, Any]:
    """Find calendar series matching a free-text query, optionally narrowed by weekday/date."""
    try:
        evs = _filter(ctx.backend.list_events(), query)
        if weekday:
            evs = [e for e in evs if e.start.weekday() == weekday_index(weekday)]
        if date_:
            evs = [e for e in evs if e.day == parse_date(date_)]
    except ValueError as exc:
        return _err(str(exc))
    by_series: dict[str, list[Event]] = defaultdict(list)
    for e in evs:
        by_series[e.series_id].append(e)
    series = [_series_summary(sorted(v, key=lambda e: e.start)) for v in by_series.values()]
    return {"status": "ok", "matches": series, "count": len(series)}


def _select(ctx: AgendaContext, query: str, weekday: str, scope: str, date_: str) -> tuple[list[Event] | None, dict | None]:
    found = find_events(ctx, query, weekday, "")
    if found["status"] != "ok":
        return None, found
    if found["count"] == 0:
        return None, {"status": "not_found", "message": f"No event matches '{query}'" + (f" on {weekday}" if weekday else "") + "."}
    if found["count"] > 1:
        return None, {"status": "ambiguous", "message": "Several series match. Ask the user which one.", "matches": found["matches"]}
    sid = found["matches"][0]["series_id"]
    occ = sorted((e for e in ctx.backend.list_events() if e.series_id == sid), key=lambda e: e.start)
    try:
        if scope == "single":
            if not date_:
                return None, _err("scope 'single' needs `date` (YYYY-MM-DD) of the occurrence.")
            occ = [e for e in occ if e.day == parse_date(date_)]
        elif scope == "from":
            if not date_:
                return None, _err("scope 'from' needs `date` (YYYY-MM-DD).")
            occ = [e for e in occ if e.day >= parse_date(date_)]
        elif scope != "all":
            return None, _err("scope must be 'all', 'from' or 'single'.")
    except ValueError as exc:
        return None, _err(str(exc))
    if not occ:
        return None, {"status": "not_found", "message": "No occurrence in that scope."}
    return occ, None


def _moved(ev: Event, tz, weekday: int | None = None, the_date: date | None = None,
           start: time | None = None, end: time | None = None) -> Event:
    """Return ``ev`` shifted: to ``the_date``, or to ``weekday`` of the same ISO week; new start/end time.
    Without ``end`` the original duration is kept."""
    if the_date is not None:
        day = the_date
    elif weekday is not None:
        day = monday_of(ev.day) + timedelta(days=weekday)
    else:
        day = ev.day
    new_start = _at(day, start or ev.start.time(), tz)
    new_end = _at(day, end, tz) if end else new_start + ev.duration
    return ev.copy(start=new_start, end=new_end)


def _describe(p: PendingChange) -> dict[str, Any]:
    groups: dict[tuple, list[Change]] = defaultdict(list)
    for c in p.changes:
        groups[(c.before.series_id, c.before.slot(), c.after.slot() if c.after else "DELETE", c.role)].append(c)
    series = []
    for (_, frm, to, role), cs in groups.items():
        series.append({"title": cs[0].before.title, "role": role, "from": frm, "to": to, "occurrences": len(cs),
                       "first_date": f"{cs[0].before.start:%Y-%m-%d}", "last_date": f"{cs[-1].before.start:%Y-%m-%d}"})
    return {"description": p.description, "action": p.action, "changes": series}


def propose_change(ctx: AgendaContext, query: str, action: str = "move", current_weekday: str = "",
                   scope: str = "all", date_: str = "", new_weekday: str = "", new_date: str = "",
                   new_start_time: str = "", new_end_time: str = "") -> dict[str, Any]:
    """Create a *pending* change (nothing is written to the calendar yet)."""
    if action not in {"move", "delete"}:
        return _err("action must be 'move' or 'delete'.")
    occ, problem = _select(ctx, query, current_weekday, scope, date_)
    if problem:
        return problem
    tz = ctx.cfg.tz
    try:
        wd = weekday_index(new_weekday) if new_weekday else None
        nd = parse_date(new_date) if new_date else None
        t0 = parse_hhmm(new_start_time) if new_start_time else None
        t1 = parse_hhmm(new_end_time) if new_end_time else None
    except ValueError as exc:
        return _err(str(exc))
    if action == "delete":
        changes = [Change(e, None) for e in occ]
        ctx.pending = PendingChange(f"Delete '{occ[0].title}' ({scope})", changes, action="delete")
        return {"status": "ok", "pending": _describe(ctx.pending), "next_step": "Confirm with the user, then hand off to the Calendar Agent."}
    if wd is None and nd is None and t0 is None and t1 is None:
        return _err("Nothing to change: give new_weekday, new_date, new_start_time and/or new_end_time.")
    if nd is not None and scope == "all" and len(occ) > 1:
        return _err("new_date only makes sense for a single occurrence (scope='single').")
    changes = [Change(e, _moved(e, tz, wd, nd, t0, t1)) for e in occ]
    if any(c.after.end <= c.after.start for c in changes):
        return _err("The new end time must be after the start time.")
    target = " ".join(x for x in [WEEKDAYS[wd] if wd is not None else "", new_date, f"at {new_start_time}" if new_start_time else "",
                                  f"until {new_end_time}" if new_end_time else ""] if x)
    ctx.pending = PendingChange(f"Move '{occ[0].title}' ({scope}) to {target}", changes,
                                wish_weekday=wd if wd is not None else (nd.weekday() if nd else None), wish_start=t0)
    return {"status": "ok", "pending": _describe(ctx.pending),
            "next_step": "Hand off to the Conflict Evaluation Agent to validate this pending change."}


def revise_pending_change(ctx: AgendaContext, weekday: str = "", start_time: str = "", end_time: str = "",
                          new_date: str = "") -> dict[str, Any]:
    """Re-target the pending change (e.g. the user picked one of the suggested slots)."""
    p = ctx.pending
    if not p or p.action != "move":
        return _err("There is no pending move to revise.")
    try:
        wd = weekday_index(weekday) if weekday else None
        nd = parse_date(new_date) if new_date else None
        t0 = parse_hhmm(start_time) if start_time else None
        t1 = parse_hhmm(end_time) if end_time else None
    except ValueError as exc:
        return _err(str(exc))
    primary = [c for c in p.changes if c.role == "primary"]
    revised = [Change(c.before, _moved(c.before, ctx.cfg.tz, wd, nd, t0, t1)) for c in primary]
    if any(c.after.end <= c.after.start for c in revised):
        return _err("The new end time must be after the start time.")
    dropped = len(p.changes) - len(primary)
    p.changes = revised
    p.wish_weekday, p.wish_start = wd, t0
    p.description = f"{p.description} [revised: {' '.join(x for x in (weekday, new_date, start_time) if x)}]"
    note = " Earlier moves of conflicting events were dropped; re-check for conflicts." if dropped else ""
    return {"status": "ok", "pending": _describe(p),
            "next_step": "Hand off to the Conflict Evaluation Agent to re-validate." + note}


def _pending_conflicts(ctx: AgendaContext) -> dict[str, Any]:
    p = ctx.pending
    moved_ids = {c.before.id for c in p.changes}
    others = [e for e in ctx.backend.list_events() if e.id not in moved_ids]
    after = [c.after for c in p.changes if c.after]
    return detect_conflicts(after, others + after, ctx.cfg)


def check_pending(ctx: AgendaContext) -> dict[str, Any]:
    if not ctx.pending:
        return _err("There is no pending change.")
    if ctx.pending.action == "delete":
        return {"status": "ok", "has_hard_conflicts": False, "conflicts": [], "note": "Deletions cannot create conflicts."}
    r = _pending_conflicts(ctx)
    r.update(status="ok", pending=_describe(ctx.pending))
    return r


def suggest_slots(ctx: AgendaContext, max_results: int = 5, weekdays: str = "Mon,Tue,Wed,Thu,Fri",
                  earliest: str = "", latest: str = "") -> dict[str, Any]:
    """Find alternative (weekday, start) slots that keep the pending change free of hard conflicts."""
    p = ctx.pending
    if not p or p.action != "move":
        return _err("There is no pending move to find alternatives for.")
    cfg = ctx.cfg
    try:
        days = [weekday_index(w) for w in weekdays.split(",") if w.strip()]
        lo = parse_hhmm(earliest or cfg.day_start)
        hi = parse_hhmm(latest or cfg.day_end)
    except ValueError as exc:
        return _err(str(exc))
    befores = [c.before for c in p.changes if c.role == "primary"]
    moved_ids = {c.before.id for c in p.changes}
    others = [e for e in ctx.backend.list_events() if e.id not in moved_ids]
    others += [c.after for c in p.changes if c.role == "blocker" and c.after]
    dur_min = int(befores[0].duration.total_seconds() // 60)
    ref_wd = p.wish_weekday if p.wish_weekday is not None else befores[0].start.weekday()
    ref_min = (p.wish_start or befores[0].start.time())
    ref_min = ref_min.hour * 60 + ref_min.minute
    results = []
    for wd in days:
        for start_min in range(lo.hour * 60 + lo.minute, hi.hour * 60 + hi.minute - dur_min + 1, 30):
            t0 = time(start_min // 60, start_min % 60)
            cand = [_moved(b, cfg.tz, wd, None, t0, None) for b in befores]
            if all(c.start == b.start for c, b in zip(cand, befores)):
                continue  # that is where the events already are
            r = detect_conflicts(cand, others, cfg)
            if r["has_hard_conflicts"]:
                continue
            end = (datetime.combine(date.today(), t0) + timedelta(minutes=dur_min)).time()
            results.append((r["soft_warning_groups"], abs(wd - ref_wd), abs(start_min - ref_min), wd, t0, end, r["conflicts"]))
    results.sort(key=lambda x: x[:3])
    # Diversify: best 2 on the requested day, then the best slot of every other day, then fill up.
    picked, per_day = [], defaultdict(int)
    for r in results:
        if r[3] == ref_wd and per_day[r[3]] < 2:
            picked.append(r); per_day[r[3]] += 1
    for r in results:
        if r[3] != ref_wd and per_day[r[3]] == 0:
            picked.append(r); per_day[r[3]] += 1
    picked += [r for r in results if r not in picked]
    out = [{"weekday": WEEKDAYS[wd], "start_time": f"{t0:%H:%M}", "end_time": f"{end:%H:%M}",
            "warnings": [f"{c['kind']} with {c['conflicts_with'] or 'quiet hours'}" for c in soft]}
           for _, _, _, wd, t0, end, soft in picked[: max(1, max_results)]]
    return {"status": "ok" if out else "none_found", "alternatives": out,
            "note": "Present these to the user. After they choose, call revise_pending_change, then hand off to the Conflict Evaluation Agent."}


# --- Two-sided negotiation: move the *blocking* event instead of (or as well as) the requested one ----------
PERSONAL_CATEGORIES = {"sport", "other"}     # things the student can reschedule on their own


def _blocking_occurrences(ctx: AgendaContext) -> dict[str, list[Event]]:
    """Calendar events (grouped per series) that hard-overlap the pending *primary* moves."""
    p = ctx.pending
    moved_ids = {c.before.id for c in p.changes}
    after = [c.after for c in p.changes if c.role == "primary" and c.after]
    out: dict[str, list[Event]] = defaultdict(list)
    for e in ctx.backend.list_events():
        if e.id in moved_ids:
            continue
        if any(a.start < e.end and e.start < a.end for a in after):
            out[e.series_id].append(e)
    return out


def suggest_blocker_moves(ctx: AgendaContext, max_results: int = 3, earliest: str = "", latest: str = "",
                          include_fixed: bool = False) -> dict[str, Any]:
    """For every event that blocks the pending move: where could *that* event go instead?

    By default only personal events (sport/other) are offered: lectures, labs and tutorials are set by
    the university, so they are only listed when ``include_fixed`` is true."""
    p = ctx.pending
    if not p or p.action != "move":
        return _err("There is no pending move to find alternatives for.")
    cfg = ctx.cfg
    try:
        lo, hi = parse_hhmm(earliest or cfg.day_start), parse_hhmm(latest or cfg.day_end)
    except ValueError as exc:
        return _err(str(exc))
    blockers = _blocking_occurrences(ctx)
    if not blockers:
        return {"status": "none_found", "blockers": [], "note": "Nothing blocks the pending move."}
    moved_ids = {c.before.id for c in p.changes}
    after = [c.after for c in p.changes if c.after]
    out, skipped = [], []
    for sid, occ in blockers.items():
        occ = sorted(occ, key=lambda e: e.start)
        first = occ[0]
        movable = first.category in PERSONAL_CATEGORIES
        if not movable and not include_fixed:
            skipped.append(f"{first.title} ({first.category}, set by the university)")
            continue
        ids = {e.id for e in occ}
        others = [e for e in ctx.backend.list_events() if e.id not in moved_ids and e.id not in ids] + after
        dur_min = int(first.duration.total_seconds() // 60)
        ref_min = first.start.hour * 60 + first.start.minute
        cands = []
        for wd in range(5):
            for start_min in range(lo.hour * 60 + lo.minute, hi.hour * 60 + hi.minute - dur_min + 1, 30):
                t0 = time(start_min // 60, start_min % 60)
                moved = [_moved(e, cfg.tz, wd, None, t0, None) for e in occ]
                if all(m.start == e.start for m, e in zip(moved, occ)):
                    continue
                r = detect_conflicts(moved, others, cfg)
                if r["has_hard_conflicts"]:
                    continue
                end = (datetime.combine(date.today(), t0) + timedelta(minutes=dur_min)).time()
                cands.append((r["soft_warning_groups"], abs(wd - first.start.weekday()), abs(start_min - ref_min), wd, t0, end))
        cands.sort(key=lambda x: x[:3])
        out.append({"event": first.title, "category": first.category, "currently": first.slot(),
                    "affected_occurrences": len(occ), "movable_by_student": movable,
                    "alternatives": [{"weekday": WEEKDAYS[wd], "start_time": f"{t0:%H:%M}", "end_time": f"{end:%H:%M}"}
                                     for _, _, _, wd, t0, end in cands[:max(1, max_results)]]})
    return {"status": "ok" if out else "none_found", "blockers": out, "not_offered": skipped,
            "note": "Present these as an alternative to moving the requested event. After the student chooses, call "
                    "move_blocking_event, then hand off to the Conflict Evaluation Agent."}


def move_blocking_event(ctx: AgendaContext, event_query: str, weekday: str, start_time: str, end_time: str = "") -> dict[str, Any]:
    """Add a move of a blocking event to the pending change (applied together with the primary move)."""
    p = ctx.pending
    if not p or p.action != "move":
        return _err("There is no pending move.")
    blockers = _blocking_occurrences(ctx)
    cand = [occ for occ in blockers.values() if _filter(occ, event_query)]
    if not cand:
        names = ", ".join(sorted({o[0].title for o in blockers.values()})) or "none"
        return _err(f"'{event_query}' does not block the pending move. Blocking events: {names}.")
    if len(cand) > 1:
        return {"status": "ambiguous", "message": "Several blocking series match; ask the student which one.",
                "matches": sorted({o[0].title for o in cand})}
    try:
        wd = weekday_index(weekday)
        t0 = parse_hhmm(start_time)
        t1 = parse_hhmm(end_time) if end_time else None
    except ValueError as exc:
        return _err(str(exc))
    occ = sorted(cand[0], key=lambda e: e.start)
    new = [Change(e, _moved(e, ctx.cfg.tz, wd, None, t0, t1), role="blocker") for e in occ]
    if any(c.after.end <= c.after.start for c in new):
        return _err("The new end time must be after the start time.")
    ids = {c.before.id for c in new}
    p.changes = [c for c in p.changes if c.before.id not in ids] + new
    p.description += f" [+ moved '{occ[0].title}' to {weekday} {start_time}]"
    return {"status": "ok", "pending": _describe(p),
            "next_step": "Hand off to the Conflict Evaluation Agent to re-validate the combined change."}


def commit_pending(ctx: AgendaContext, allow_conflicts: bool = False) -> dict[str, Any]:
    p = ctx.pending
    if not p:
        return _err("There is no pending change.")
    if p.action == "move":
        check = _pending_conflicts(ctx)
        if check["has_hard_conflicts"] and not allow_conflicts:
            return {"status": "blocked", "message": "Hard conflicts exist. Ask the user to decide, or set allow_conflicts=true "
                    "only after explicit user approval.", "conflicts": check["conflicts"]}
    done = 0
    for c in p.changes:
        if c.after is None:
            ctx.backend.delete_event(c.before.id)
        else:
            ctx.backend.update_event(c.after)
        done += 1
    summary = _describe(p)
    ctx.pending = None
    return {"status": "ok", "applied_occurrences": done, "summary": summary}


def cancel_pending(ctx: AgendaContext) -> dict[str, Any]:
    ctx.pending = None
    return {"status": "ok", "message": "Pending change discarded."}


# ======================================================================================
# 3. Read-only helpers
# ======================================================================================
def list_events(ctx: AgendaContext, from_date: str = "", to_date: str = "", query: str = "", limit: int = 40) -> dict[str, Any]:
    try:
        d0 = parse_date(from_date) if from_date else None
        d1 = parse_date(to_date) if to_date else d0
    except ValueError as exc:
        return _err(str(exc))
    evs = ctx.backend.list_events()
    if d0:
        evs = [e for e in evs if d0 <= e.day <= (d1 or d0)]
    if query:
        evs = _filter(evs, query)
    return {"status": "ok", "total": len(evs), "shown": min(len(evs), limit),
            "events": [f"{e.start:%a %Y-%m-%d} {e.start:%H:%M}-{e.end:%H:%M} | {e.title} | {e.location}" for e in evs[:limit]]}


def calendar_overview(ctx: AgendaContext) -> dict[str, Any]:
    by_series: dict[str, list[Event]] = defaultdict(list)
    for e in ctx.backend.list_events():
        by_series[e.series_id].append(e)
    rows = sorted((_series_summary(sorted(v, key=lambda e: e.start)) for v in by_series.values()),
                  key=lambda s: (weekday_index(s["slot"][:3]), s["slot"][4:]))
    return {"status": "ok", "backend": ctx.backend.name, "series": [
        f"{r['slot']} | {r['title']} | {r['location']} | {r['occurrences']}x ({r['first_date']} -> {r['last_date']})" for r in rows]}


def export_ics(ctx: AgendaContext, filename: str = "agenda.ics") -> dict[str, Any]:
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", filename) or "agenda.ics"
    if not name.endswith(".ics"):
        name += ".ics"
    evs = ctx.backend.list_events()
    path = write_ics(evs, ctx.cfg.export_dir / name)
    return {"status": "ok", "file": str(path), "events": len(evs)}
