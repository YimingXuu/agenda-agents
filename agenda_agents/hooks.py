"""Console visibility: print every handoff and tool call so the agent collaboration is observable."""
from __future__ import annotations

from agents import RunHooks

from .models import AgendaContext


class ConsoleHooks(RunHooks[AgendaContext]):
    async def on_agent_start(self, context, agent) -> None:
        print(f"   ▶ {agent.name}")

    async def on_handoff(self, context, from_agent, to_agent) -> None:
        print(f"   🔀 handoff: {from_agent.name} → {to_agent.name}")

    async def on_tool_start(self, context, agent, tool) -> None:
        print(f"   🔧 {agent.name} calls {tool.name}")
