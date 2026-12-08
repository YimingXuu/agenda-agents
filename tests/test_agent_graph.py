"""Checks the agent wiring (needs `pip install -r requirements.txt`; no API calls are made)."""
import unittest
from datetime import date
from pathlib import Path

try:
    import agents  # noqa: F401
    HAVE_SDK = True
except ImportError:
    HAVE_SDK = False


@unittest.skipUnless(HAVE_SDK, "openai-agents is not installed")
class AgentGraphTests(unittest.TestCase):
    def setUp(self):
        from agenda_agents.agents_graph import build_agents
        from agenda_agents.config import Config
        self.team = build_agents(Config(today=date(2027, 2, 10), store_path=Path("/tmp/x.json")))

    @staticmethod
    def handoff_names(agent):
        return {getattr(h, "agent_name", getattr(h, "name", None)) for h in agent.handoffs}

    def test_six_distinct_agents(self):
        self.assertEqual(len({a.name for a in self.team.all}), 6)

    def test_import_pipeline_is_wired(self):
        self.assertEqual(self.handoff_names(self.team.parsing), {self.team.conflict.name})
        self.assertIn(self.team.calendar.name, self.handoff_names(self.team.conflict))
        self.assertIn(self.team.resolution.name, self.handoff_names(self.team.conflict))

    def test_change_pipeline_is_wired(self):
        self.assertIn(self.team.change.name, self.handoff_names(self.team.concierge))
        self.assertEqual(self.handoff_names(self.team.change), {self.team.conflict.name})
        self.assertIn(self.team.conflict.name, self.handoff_names(self.team.resolution))

    def test_resolution_agent_can_negotiate_both_sides(self):
        tools = {t.name for t in self.team.resolution.tools}
        self.assertTrue({"suggest_alternative_slots", "suggest_blocker_moves", "move_blocking_event",
                         "revise_pending_change"} <= tools)
        self.assertFalse(any(t.startswith("commit_") for t in tools))

    def test_only_calendar_agent_can_write(self):
        writers = {a.name for a in self.team.all if any(t.name.startswith("commit_") for t in a.tools)}
        self.assertEqual(writers, {self.team.calendar.name})


if __name__ == "__main__":
    unittest.main()
