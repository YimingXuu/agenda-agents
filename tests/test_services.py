"""Offline tests for the deterministic layer (no API key, no network).
Run:  python -m unittest discover -s tests -v"""
import tempfile
import unittest
from datetime import date
from pathlib import Path

from agenda_agents import services as S
from agenda_agents.calendar_backends.local import LocalCalendar
from agenda_agents.config import ROOT, Config
from agenda_agents.extraction import extract_pdf
from agenda_agents.models import AgendaContext

SAMPLE = ROOT / "data" / "sample_schedule.pdf"
TERM_START = date(2027, 2, 15)  # a Monday


def make_ctx(tmp: str) -> AgendaContext:
    cfg = Config(term_start=TERM_START, term_weeks=4, today=date(2027, 2, 10),
                 store_path=Path(tmp) / "cal.json", export_dir=Path(tmp) / "exports")
    return AgendaContext(cfg=cfg, backend=LocalCalendar(cfg.store_path))


def import_sample(ctx):
    entries = extract_pdf(str(SAMPLE))["suggested_entries"]
    S.stage_schedule(ctx, entries)
    return S.commit_staged(ctx)


class ExtractionTests(unittest.TestCase):
    def test_pdf_table_is_parsed(self):
        r = extract_pdf(str(SAMPLE))
        self.assertFalse(r["needs_vision"])
        self.assertEqual(len(r["suggested_entries"]), 11)
        soccer = next(e for e in r["suggested_entries"] if "Soccer" in e["title"])
        self.assertEqual((soccer["weekday"], soccer["start_time"], soccer["end_time"], soccer["category"]),
                         ("Wednesday", "18:00", "19:30", "sport"))
        guest = next(e for e in r["suggested_entries"] if "Guest" in e["title"])
        self.assertEqual((guest["week_from"], guest["week_to"]), (3, 6))


class ImportTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ctx = make_ctx(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_stage_expands_weeks_and_ranges(self):
        entries = extract_pdf(str(SAMPLE))["suggested_entries"]
        r = S.stage_schedule(self.ctx, entries)
        # 10 weekly series * 4 weeks + guest lecture in weeks 3-4 (clamped to 4-week term) = 42
        self.assertEqual(r["staged_occurrences"], 42)
        self.assertEqual(r["term_start"], "2027-02-15")

    def test_clean_import_has_no_hard_conflicts_and_is_idempotent(self):
        res = import_sample(self.ctx)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["created"], 42)
        self.assertEqual(len(self.ctx.backend.list_events()), 42)
        # importing the same schedule again must not duplicate anything
        entries = extract_pdf(str(SAMPLE))["suggested_entries"]
        S.stage_schedule(self.ctx, entries)
        check = S.check_staged(self.ctx)
        self.assertEqual(check["new_occurrences"], 0)
        self.assertEqual(S.commit_staged(self.ctx)["created"], 0)

    def test_invalid_entry_is_reported_not_crashing(self):
        r = S.stage_schedule(self.ctx, [{"title": "X", "weekday": "Funday", "start_time": "09:00", "end_time": "10:00"},
                                         {"title": "Y", "weekday": "Mon", "start_time": "10:00", "end_time": "09:00"}])
        self.assertEqual(r["status"], "error")
        self.assertEqual(len(r["errors"]), 2)

    def test_internal_overlap_in_import_is_hard_conflict(self):
        S.stage_schedule(self.ctx, [
            {"title": "A", "weekday": "Mon", "start_time": "09:00", "end_time": "11:00"},
            {"title": "B", "weekday": "Mon", "start_time": "10:00", "end_time": "12:00"}])
        check = S.check_staged(self.ctx)
        self.assertTrue(check["has_hard_conflicts"])
        self.assertEqual(S.commit_staged(self.ctx)["status"], "blocked")
        self.assertEqual(S.commit_staged(self.ctx, allow_conflicts=True)["status"], "ok")


class ChangeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ctx = make_ctx(self._tmp.name)
        import_sample(self.ctx)

    def tearDown(self):
        self._tmp.cleanup()

    def test_find_and_ambiguity(self):
        self.assertEqual(S.find_events(self.ctx, "soccer")["count"], 1)
        r = S.propose_change(self.ctx, "machine learning", new_weekday="Friday")
        self.assertEqual(r["status"], "ambiguous")  # lecture + lab
        r = S.propose_change(self.ctx, "machine learning", current_weekday="Wednesday", new_weekday="Friday")
        self.assertEqual(r["status"], "ok")

    def test_move_soccer_wed_to_tue_creates_hard_conflict(self):
        r = S.propose_change(self.ctx, "soccer practice", current_weekday="Wednesday", new_weekday="Tuesday")
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["pending"]["changes"][0]["to"], "Tue 18:00-19:30")
        check = S.check_pending(self.ctx)
        self.assertTrue(check["has_hard_conflicts"])
        c = check["conflicts"][0]
        self.assertEqual((c["event"], c["conflicts_with"], c["occurrences"]), ("Soccer Practice", "Statistics Tutorial", 4))
        blocked = S.commit_pending(self.ctx)
        self.assertEqual(blocked["status"], "blocked")
        # calendar untouched while blocked
        soccer = [e for e in self.ctx.backend.list_events() if "Soccer" in e.title]
        self.assertTrue(all(e.start.weekday() == 2 for e in soccer))

    def test_suggestions_are_conflict_free_and_resolution_commits(self):
        S.propose_change(self.ctx, "soccer practice", current_weekday="Wednesday", new_weekday="Tuesday")
        sug = S.suggest_slots(self.ctx, max_results=5)
        self.assertEqual(sug["status"], "ok")
        first = sug["alternatives"][0]
        self.assertEqual(first["weekday"], "Tuesday")  # closest to the wish
        self.assertGreaterEqual(first["start_time"], "19:00")
        r = S.revise_pending_change(self.ctx, weekday=first["weekday"], start_time=first["start_time"])
        self.assertEqual(r["status"], "ok")
        self.assertFalse(S.check_pending(self.ctx)["has_hard_conflicts"])
        done = S.commit_pending(self.ctx)
        self.assertEqual((done["status"], done["applied_occurrences"]), ("ok", 4))
        soccer = [e for e in self.ctx.backend.list_events() if "Soccer" in e.title]
        self.assertTrue(all(e.start.weekday() == 1 and e.start.strftime("%H:%M") == first["start_time"] for e in soccer))
        self.assertIsNone(self.ctx.pending)

    def test_suggestions_are_diverse_across_days(self):
        S.propose_change(self.ctx, "soccer practice", current_weekday="Wednesday", new_weekday="Tuesday")
        days = [a["weekday"] for a in S.suggest_slots(self.ctx, max_results=5)["alternatives"]]
        self.assertGreaterEqual(len(set(days)), 3)
        self.assertEqual(days[:2], ["Tuesday", "Tuesday"])

    def test_clean_move_commits_directly(self):
        S.propose_change(self.ctx, "project work", new_weekday="Thursday")
        # Thu 10:00-12:00 overlaps 'Business Strategy' (09:00-11:00) -> hard conflict
        self.assertTrue(S.check_pending(self.ctx)["has_hard_conflicts"])
        S.cancel_pending(self.ctx)
        S.propose_change(self.ctx, "project work", new_weekday="Friday", new_start_time="08:30", new_end_time="09:30")
        self.assertFalse(S.check_pending(self.ctx)["has_hard_conflicts"])
        self.assertEqual(S.commit_pending(self.ctx)["status"], "ok")

    def test_single_occurrence_move(self):
        r = S.propose_change(self.ctx, "machine learning lecture", scope="single", date_="2027-02-22",
                             new_start_time="16:00")
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["pending"]["changes"][0]["occurrences"], 1)
        self.assertEqual(S.commit_pending(self.ctx)["applied_occurrences"], 1)
        evs = [e for e in self.ctx.backend.list_events() if e.title.startswith("Machine Learning (Lecture)")]
        moved = [e for e in evs if e.start.strftime("%H:%M") == "16:00"]
        self.assertEqual(len(moved), 1)
        self.assertEqual(moved[0].end.strftime("%H:%M"), "18:00")  # duration kept (2h)

    def test_single_scope_requires_date(self):
        self.assertEqual(S.propose_change(self.ctx, "soccer", scope="single", new_weekday="Fri")["status"], "error")

    def test_delete_flow(self):
        S.propose_change(self.ctx, "guest lecture", action="delete")
        self.assertEqual(S.check_pending(self.ctx)["has_hard_conflicts"], False)
        before = len(self.ctx.backend.list_events())
        S.commit_pending(self.ctx)
        self.assertEqual(len(self.ctx.backend.list_events()), before - 2)  # weeks 3-4 only

    def test_bad_inputs_return_errors(self):
        self.assertEqual(S.propose_change(self.ctx, "soccer", new_weekday="Funday")["status"], "error")
        self.assertEqual(S.propose_change(self.ctx, "unicorn yoga", new_weekday="Mon")["status"], "not_found")
        self.assertEqual(S.propose_change(self.ctx, "soccer")["status"], "error")

    def test_tight_gap_is_soft_only(self):
        S.propose_change(self.ctx, "soccer practice", current_weekday="Wednesday", new_weekday="Tuesday", new_start_time="19:05", new_end_time="20:30")
        c = S.check_pending(self.ctx)
        self.assertFalse(c["has_hard_conflicts"])
        self.assertEqual(c["conflicts"][0]["kind"], "tight_gap")
        self.assertEqual(S.commit_pending(self.ctx)["status"], "ok")


class BlockerNegotiationTests(unittest.TestCase):
    """Two-sided negotiation: move the BLOCKING event instead of the requested one."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ctx = make_ctx(self._tmp.name)
        import_sample(self.ctx)
        S.propose_change(self.ctx, "soccer practice", current_weekday="Wednesday", new_weekday="Tuesday")

    def tearDown(self):
        self._tmp.cleanup()

    def test_university_classes_are_not_offered_by_default(self):
        r = S.suggest_blocker_moves(self.ctx)          # blocker = Statistics Tutorial (a tutorial)
        self.assertEqual(r["status"], "none_found")
        self.assertIn("Statistics Tutorial", r["not_offered"][0])
        fixed = S.suggest_blocker_moves(self.ctx, include_fixed=True)
        self.assertEqual(fixed["blockers"][0]["event"], "Statistics Tutorial")
        self.assertFalse(fixed["blockers"][0]["movable_by_student"])

    def test_move_personal_blocker_and_commit_both(self):
        S.cancel_pending(self.ctx)
        # Tutorial -> Wednesday 18:00 collides with Soccer Practice (Wed 18:00-19:30), a personal event
        S.propose_change(self.ctx, "statistics tutorial", new_weekday="Wednesday", new_start_time="18:00")
        self.assertTrue(S.check_pending(self.ctx)["has_hard_conflicts"])
        r = S.suggest_blocker_moves(self.ctx, max_results=3)
        self.assertEqual(r["status"], "ok")
        soccer = r["blockers"][0]
        self.assertEqual((soccer["event"], soccer["category"], soccer["movable_by_student"]), ("Soccer Practice", "sport", True))
        self.assertTrue(soccer["alternatives"])
        alt = soccer["alternatives"][0]
        m = S.move_blocking_event(self.ctx, "soccer", alt["weekday"], alt["start_time"])
        self.assertEqual(m["status"], "ok")
        self.assertEqual({c["role"] for c in m["pending"]["changes"]}, {"primary", "blocker"})
        self.assertFalse(S.check_pending(self.ctx)["has_hard_conflicts"])
        done = S.commit_pending(self.ctx)
        self.assertEqual((done["status"], done["applied_occurrences"]), ("ok", 8))     # 4 tutorials + 4 soccer
        evs = self.ctx.backend.list_events()
        tutorials = [e for e in evs if "Statistics" in e.title]
        soccers = [e for e in evs if "Soccer" in e.title]
        self.assertTrue(all((e.start.weekday(), e.start.strftime("%H:%M")) == (2, "18:00") for e in tutorials))
        want_day = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"].index(alt["weekday"])
        self.assertTrue(all((e.start.weekday(), e.start.strftime("%H:%M")) == (want_day, alt["start_time"]) for e in soccers))
        self.assertIsNone(self.ctx.pending)

    def test_blocker_move_that_collides_with_the_primary_move_is_blocked(self):
        S.cancel_pending(self.ctx)
        S.propose_change(self.ctx, "statistics tutorial", new_weekday="Wednesday", new_start_time="18:00")
        # put soccer at exactly the same slot again -> candidates overlap each other
        S.move_blocking_event(self.ctx, "soccer", "Wednesday", "18:30")
        self.assertTrue(S.check_pending(self.ctx)["has_hard_conflicts"])
        self.assertEqual(S.commit_pending(self.ctx)["status"], "blocked")

    def test_unrelated_event_cannot_be_moved_as_blocker(self):
        S.cancel_pending(self.ctx)
        S.propose_change(self.ctx, "statistics tutorial", new_weekday="Wednesday", new_start_time="18:00")
        self.assertEqual(S.move_blocking_event(self.ctx, "deep learning", "Friday", "09:00")["status"], "error")

    def test_revising_the_primary_move_drops_blocker_moves(self):
        S.cancel_pending(self.ctx)
        S.propose_change(self.ctx, "statistics tutorial", new_weekday="Wednesday", new_start_time="18:00")
        S.move_blocking_event(self.ctx, "soccer", "Thursday", "18:00")
        r = S.revise_pending_change(self.ctx, weekday="Tuesday", start_time="19:30")
        self.assertEqual({c["role"] for c in r["pending"]["changes"]}, {"primary"})


class PersistenceAndExportTests(unittest.TestCase):
    def test_backend_persists_and_ics_exports(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = make_ctx(tmp)
            import_sample(ctx)
            reopened = LocalCalendar(ctx.cfg.store_path)
            self.assertEqual(len(reopened.list_events()), 42)
            r = S.export_ics(ctx, "my plan")
            text = Path(r["file"]).read_text()
            self.assertTrue(text.startswith("BEGIN:VCALENDAR"))
            self.assertEqual(text.count("BEGIN:VEVENT"), 42)
            self.assertIn("SUMMARY:Soccer Practice", text)
            self.assertTrue(r["file"].endswith(".ics"))

    def test_overview_and_listing(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = make_ctx(tmp)
            import_sample(ctx)
            ov = S.calendar_overview(ctx)
            self.assertEqual(len(ov["series"]), 11)
            day = S.list_events(ctx, from_date="2027-02-16")  # Tuesday
            self.assertEqual(day["total"], 2)

class DatedEntryTests(unittest.TestCase):
    def test_dated_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = make_ctx(tmp)
            entries = [
                {"title": "Lecture A", "weekday": "", "start_time": "13:00", "end_time": "15:00", "location": "B422",
                 "category": "lecture", "notes": "", "week_from": 0, "week_to": 0, "date": "2026-12-08"},
                {"title": "Oral exam", "weekday": "", "start_time": "08:30", "end_time": "16:00", "location": "",
                 "category": "other", "notes": "", "week_from": 0, "week_to": 0, "date": "2027-01-27"},
            ]
            r = S.stage_schedule(ctx, entries)
            self.assertEqual(r["staged_occurrences"], 2)
            self.assertEqual(r["errors"], [])
            self.assertFalse(S.check_staged(ctx)["has_hard_conflicts"])
            self.assertEqual(S.commit_staged(ctx)["created"], 2)
            self.assertEqual(S.list_events(ctx, from_date="2027-01-27")["total"], 1)

if __name__ == "__main__":
    unittest.main()
