"""No-API-key walkthrough of the whole pipeline using the *tool layer only*.

It replays the same sequence the agents follow (Parsing -> Conflict Evaluation -> Calendar, then
Change Management -> Conflict Evaluation -> Resolution -> Calendar), but with deterministic code
instead of LLM decisions. Use it to verify your installation and to see what each agent's tools do.

    python -m agenda_agents.offline_demo
"""
from __future__ import annotations

import json
import tempfile
from datetime import timedelta
from pathlib import Path

from . import services as S
from .calendar_backends.local import LocalCalendar
from .config import ROOT, Config
from .extraction import extract_pdf
from .models import AgendaContext


def say(agent: str, msg: str) -> None:
    print(f"[{agent}] {msg}")


def main() -> None:
    cfg = Config.from_env()
    with tempfile.TemporaryDirectory() as tmp:
        cfg.store_path = Path(tmp) / "calendar.json"
        cfg.export_dir = Path(tmp) / "exports"
        ctx = AgendaContext(cfg=cfg, backend=LocalCalendar(cfg.store_path))
        print(f"Term: Monday {cfg.term_start}, {cfg.term_weeks} weeks (offline demo, temporary calendar)\n")

        print("=== 1. IMPORT: data/sample_schedule.pdf ===")
        src = extract_pdf(str(ROOT / "data" / "sample_schedule.pdf"))
        say("Parsing Agent", f"extracted {len(src['suggested_entries'])} weekly entries from the PDF table")
        st = S.stage_schedule(ctx, src["suggested_entries"])
        say("Parsing Agent", f"staged {st['staged_occurrences']} dated events -> handoff to Conflict Evaluation Agent")
        chk = S.check_staged(ctx)
        say("Conflict Evaluation Agent", f"hard conflicts: {chk['hard_conflict_groups']}, soft warnings: {chk['soft_warning_groups']} -> handoff to Calendar Agent")
        res = S.commit_staged(ctx)
        say("Calendar Agent", f"created {res['created']} events via the calendar API ({ctx.backend.name})")

        print("\n=== 2. CHANGE: 'move soccer practice from Wednesday to Tuesday' ===")
        p = S.propose_change(ctx, "soccer practice", current_weekday="Wednesday", new_weekday="Tuesday")
        say("Change Management Agent", f"pending: {p['pending']['changes'][0]['from']} -> {p['pending']['changes'][0]['to']} -> handoff to Conflict Evaluation Agent")
        chk = S.check_pending(ctx)
        for c in chk["conflicts"]:
            say("Conflict Evaluation Agent", f"{c['severity'].upper()} {c['kind']}: {c['event']} ({c['event_slot']}) vs "
                f"{c['conflicts_with']} ({c['other_slot']}) on {c['occurrences']} dates -> handoff to Resolution Agent")
        blocked = S.commit_pending(ctx)
        say("Calendar Agent", f"commit without approval is refused: status={blocked['status']}")
        sug = S.suggest_slots(ctx, max_results=4)
        say("Resolution Agent", "conflict-free alternatives:")
        for i, a in enumerate(sug["alternatives"], 1):
            print(f"      {i}. {a['weekday']} {a['start_time']}-{a['end_time']} {a['warnings'] or ''}")
        pick = sug["alternatives"][0]
        say("Resolution Agent", f"(user picks option 1) -> revise pending change to {pick['weekday']} {pick['start_time']}")
        S.revise_pending_change(ctx, weekday=pick["weekday"], start_time=pick["start_time"])
        chk = S.check_pending(ctx)
        say("Conflict Evaluation Agent", f"re-check: hard conflicts = {chk['hard_conflict_groups']} -> handoff to Calendar Agent")
        done = S.commit_pending(ctx)
        say("Calendar Agent", f"updated {done['applied_occurrences']} events")

        print("\n=== 3. CHANGE (two-sided negotiation): 'move the Statistics Tutorial to 19:30' ===")
        p = S.propose_change(ctx, "statistics tutorial", new_start_time="19:30")
        say("Change Management Agent", f"pending: {p['pending']['changes'][0]['from']} -> {p['pending']['changes'][0]['to']} -> handoff to Conflict Evaluation Agent")
        chk = S.check_pending(ctx)
        for c in chk["conflicts"]:
            say("Conflict Evaluation Agent", f"{c['severity'].upper()} {c['kind']}: {c['event']} vs {c['conflicts_with']} ({c['other_slot']}) -> handoff to Resolution Agent")
        bm = S.suggest_blocker_moves(ctx, max_results=3)
        for b in bm["blockers"]:
            say("Resolution Agent", f"instead of moving the tutorial, move '{b['event']}' (now {b['currently']}):")
            for i, a in enumerate(b["alternatives"], 1):
                print(f"      {i}. {a['weekday']} {a['start_time']}-{a['end_time']}")
        b = bm["blockers"][0]
        pick = b["alternatives"][0]
        say("Resolution Agent", f"(user picks option 1) -> move '{b['event']}' to {pick['weekday']} {pick['start_time']}")
        S.move_blocking_event(ctx, b["event"], pick["weekday"], pick["start_time"])
        chk = S.check_pending(ctx)
        say("Conflict Evaluation Agent", f"re-check of the combined change: hard conflicts = {chk['hard_conflict_groups']} -> handoff to Calendar Agent")
        done = S.commit_pending(ctx)
        say("Calendar Agent", f"updated {done['applied_occurrences']} events (tutorial + {b['event']})")

        print("\n=== 4. Result ===")
        print(json.dumps(S.list_events(ctx, from_date=str(cfg.term_start + timedelta(days=1)))["events"], indent=2))
        out = S.export_ics(ctx, "demo.ics")
        say("Calendar Agent", f"exported {out['events']} events to an .ics file (temporary in this demo)")
    print("\nOK - tool layer works. Now try the real agents: python -m agenda_agents --demo")


if __name__ == "__main__":
    main()
