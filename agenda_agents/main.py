"""Command line interface.

    python -m agenda_agents              interactive chat with the agent team
    python -m agenda_agents --demo       scripted conversation (needs OPENAI_API_KEY)
    python -m agenda_agents --offline    deterministic walkthrough without an LLM
    python -m agenda_agents --reset      empty the calendar and exit
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import uuid

from .calendar_backends import make_backend
from .config import Config
from .models import AgendaContext

HELP = """Commands: /events  list calendar overview | /export  write .ics | /reset  empty calendar | /help | /quit
Try: "Import my schedule from data/sample_schedule.pdf"  then  "Move soccer practice from Wednesday to Tuesday"
"""

DEMO_SCRIPT = [
    "Please import my class schedule from data/sample_schedule.pdf",
    "Move soccer practice from Wednesday to Tuesday",
    "I'll take the first option you suggested.",
    "What does my Tuesday look like in the first week?",
    "Export my calendar to an .ics file.",
]


def _need_key(cfg: Config) -> bool:
    if cfg.use_azure or os.environ.get("OPENAI_API_KEY"):
        return False
    print("No credentials found. Copy .env.example to .env and fill in AZURE_OPENAI_* (or OPENAI_API_KEY),\n"
          "or run `python -m agenda_agents --offline` for the no-LLM walkthrough.")
    return True


async def run_turn(team, current, history, ctx, user_text: str):
    from agents import Runner, trace

    from .hooks import ConsoleHooks

    history = history + [{"role": "user", "content": user_text}]
    with trace("Agenda Agents", group_id=ctx_id(ctx)):
        result = await Runner.run(current, history, context=ctx, hooks=ConsoleHooks(), max_turns=25)
    print(f"\n{result.last_agent.name}: {result.final_output}")
    # Stay with the specialist while a job is open (staged import / pending change / clarification);
    # otherwise the next request starts again at the Concierge.
    from .agents_graph import CHANGE, PARSING
    stay = bool(ctx.pending or ctx.staged) or result.last_agent.name in {PARSING, CHANGE}
    return (result.last_agent if stay else team.concierge), result.to_input_list()


_SESSION = uuid.uuid4().hex[:16]


def ctx_id(_ctx) -> str:
    return f"agenda-{_SESSION}"


async def chat(cfg: Config, scripted: list[str] | None = None) -> None:
    from .agents_graph import build_agents
    from .llm import configure_sdk
    from .services import calendar_overview, export_ics

    configure_sdk(cfg)

    ctx = AgendaContext(cfg=cfg, backend=make_backend(cfg))
    team = build_agents(cfg)
    current, history = team.concierge, []
    print(f"Agenda Agents | backend: {ctx.backend.name} | term starts {cfg.term_start} ({cfg.term_weeks} weeks)\n{HELP}")
    queue = list(scripted or [])
    while True:
        if scripted is not None:
            if not queue:
                break
            text = queue.pop(0)
            print(f"\nYou > {text}")
        else:
            try:
                text = (await asyncio.to_thread(input, "\nYou > ")).strip()
            except (EOFError, KeyboardInterrupt):
                break
        if not text:
            continue
        if text in {"/quit", "/exit"}:
            break
        if text == "/help":
            print(HELP)
        elif text == "/events":
            print("\n".join(calendar_overview(ctx)["series"]) or "(calendar is empty)")
        elif text == "/export":
            print(export_ics(ctx)["file"])
        elif text == "/reset":
            ctx.backend.clear()
            ctx.staged, ctx.pending = [], None
            current, history = team.concierge, []
            print("Calendar emptied and conversation reset.")
        else:
            current, history = await run_turn(team, current, history, ctx, text)
    print("Bye!")


def _utf8_console() -> None:
    """Agents print arrows/emoji; make that safe on Windows consoles and piped output (cp1252)."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    ap = argparse.ArgumentParser(prog="agenda_agents", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--demo", action="store_true", help="run a scripted conversation with the real agents")
    ap.add_argument("--offline", action="store_true", help="deterministic walkthrough, no API key needed")
    ap.add_argument("--reset", action="store_true", help="empty the calendar and exit")
    ap.add_argument("--backend", choices=["local", "google"], help="override CALENDAR_BACKEND")
    args = ap.parse_args(argv)

    if args.offline:
        from .offline_demo import main as offline
        offline()
        return 0
    cfg = Config.from_env()
    if args.backend:
        cfg.calendar_backend = args.backend
    if args.reset:
        make_backend(cfg).clear()
        print("Calendar emptied.")
        return 0
    if _need_key(cfg):
        return 1
    try:
        import agents  # noqa: F401
    except ImportError:
        print("The OpenAI Agents SDK is missing. Run: pip install -r requirements.txt")
        return 1
    asyncio.run(chat(cfg, DEMO_SCRIPT if args.demo else None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
