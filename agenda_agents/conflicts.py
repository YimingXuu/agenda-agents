"""Deterministic conflict detection (the *Conflict Evaluation Agent*'s tool)."""
from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Any

from .config import EARLIEST_START, LATEST_END, Config
from .models import Event, parse_hhmm


def _gap_minutes(a: Event, b: Event) -> float:
    if a.end <= b.start:
        return (b.start - a.end).total_seconds() / 60
    return (a.start - b.end).total_seconds() / 60


def detect_conflicts(candidates: list[Event], others: list[Event], cfg: Config) -> dict[str, Any]:
    """Compare ``candidates`` with ``others`` (and quiet hours).

    * hard  / overlap        – the two events overlap in time
    * soft  / tight_gap      – less than ``cfg.min_gap_minutes`` between them
    * soft  / outside_hours  – starts before 07:00 or ends after 22:00
    Results are grouped per (event series, other series, weekday/time) so a conflict that
    repeats every week is reported once with its list of dates."""
    earliest, latest = parse_hhmm(EARLIEST_START), parse_hhmm(LATEST_END)
    seen_pairs: set[frozenset[str]] = set()
    groups: dict[tuple, dict[str, Any]] = {}

    def add(kind: str, severity: str, c: Event, o: Event | None) -> None:
        key = (kind, c.series_id, o.series_id if o else "", c.start.weekday(), c.start.time(), o.start.time() if o else None)
        g = groups.setdefault(key, {
            "severity": severity, "kind": kind, "event": c.title, "event_slot": c.slot(),
            "conflicts_with": o.title if o else "", "other_slot": o.slot() if o else "",
            "other_location": o.location if o else "", "dates": [],
        })
        g["dates"].append(f"{c.start:%Y-%m-%d}")

    for c in candidates:
        for o in others:
            if o.id == c.id or c.start.date() != o.start.date():
                continue
            pair = frozenset((c.id, o.id))
            if pair in seen_pairs:
                continue
            if c.start < o.end and o.start < c.end:
                seen_pairs.add(pair)
                add("overlap", "hard", c, o)
            elif _gap_minutes(c, o) < cfg.min_gap_minutes:
                seen_pairs.add(pair)
                add("tight_gap", "soft", c, o)
        if c.start.time() < earliest or c.end.time() > latest or c.end.date() != c.start.date():
            add("outside_hours", "soft", c, None)

    items = sorted(groups.values(), key=lambda g: (g["severity"] != "hard", g["dates"][0]))
    for g in items:
        g["occurrences"] = len(g["dates"])
        g["dates"] = g["dates"][:6] + (["..."] if len(g["dates"]) > 6 else [])
    hard = sum(1 for g in items if g["severity"] == "hard")
    return {
        "has_hard_conflicts": hard > 0,
        "hard_conflict_groups": hard,
        "soft_warning_groups": len(items) - hard,
        "conflicts": items,
    }
