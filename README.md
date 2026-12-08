# Agenda Agents

A multi-agent system built with the **OpenAI Agents SDK** that turns a static class schedule (PDF or screenshot)
into a digital calendar and keeps it up to date when things change.

> Applied AI: Industrial Perspectives – *Anatomy of an Agent* (element61) – individual assignment.
> Author: Yiming Xu (r1161986)
> Full technical documentation: [`docs/Technical_Documentation.docx`](docs/Technical_Documentation.docx)

```
Student ─> Concierge ─┬─> Parsing ───────> Conflict Evaluation ─┬─> Calendar      (import)
                      ├─> Change Mgmt ───> Conflict Evaluation ─┤                 (change)
                      └─> Calendar                              └─> Resolution ─┬─> Conflict Evaluation
                                                                                └─> Calendar
```

| Agent | Role |
|---|---|
| Concierge | Routes the request; answers read-only questions |
| Parsing | PDF/screenshot → structured weekly entries (pdfplumber + vision model) |
| Change Management | "Move soccer from Wednesday to Tuesday" → a *pending* change |
| Conflict Evaluation | Quality gate: overlaps (hard) / tight gaps & quiet hours (soft) |
| Resolution | Negotiates a way out of a conflict with the student: conflict-free alternative slots for the requested event **or** for the blocking event (two-sided negotiation; university classes are never proposed to move unless asked) |
| Calendar | The **only** agent that writes to the calendar API; also exports `.ics` |

## Quick start

Requires Python 3.10+. The offline check and unit tests need **no** credentials or network (apart from `pip install`).
Running the real agents (`--demo`, interactive chat) needs the Azure OpenAI credentials from the lecture (Option A) or an OpenAI API key (Option B).

```bash
# 1. create an environment and install
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 2. configure
cp .env.example .env                 # Windows: copy .env.example .env
#    then edit .env: fill in the AZURE_OPENAI_* lines from the lecture (Option A),
#    or OPENAI_API_KEY (Option B). Optionally TERM_START=YYYY-MM-DD (a Monday)

# 3. verify the installation (no API key / network needed)
python -m agenda_agents --offline          # deterministic walkthrough of all three scenarios
python -m unittest discover -s tests -v    # 28 tests (23 offline + 5 agent-wiring tests that need the SDK)

# 4. run the agents
python -m agenda_agents --demo       # scripted conversation
python -m agenda_agents              # interactive chat
```

Things to type in the interactive chat:

```
Import my schedule from data/sample_schedule.pdf
Import my schedule from data/sample_schedule.png        (screenshot -> vision model)
Move soccer practice from Wednesday to Tuesday          (creates a conflict -> Resolution Agent)
Move the Statistics Tutorial to Wednesday 18:00         (blocked by soccer -> Resolution Agent offers to move soccer instead)
Move the Machine Learning lecture on <date> to 16:00    (single occurrence)
Cancel the guest lecture
What do I have on Tuesday?
/events   /export   /reset   /quit
```

The default calendar is a local JSON file (`.agenda/calendar.json`) behind the same API a real calendar would have.
Use `/export` to get an `.ics` file you can import into Google Calendar, iCloud or Outlook, or switch to the live
Google Calendar backend (`pip install -r requirements-google.txt`, `CALENDAR_BACKEND=google`, see the header of
`agenda_agents/calendar_backends/google.py`).

## Project layout

```
agenda_agents/
  agents_graph.py   the 6 agents, their prompts and the handoff graph
  tools.py          @function_tool wrappers (what the LLM can call)
  services.py       business logic: staging, change proposals, slot search, commit
  conflicts.py      deterministic conflict detection
  extraction.py     PDF text/tables + screenshot transcription (vision)
  calendar_backends/  local JSON calendar, Google Calendar
  ics.py  models.py  config.py  hooks.py  main.py  offline_demo.py
data/               sample_schedule.pdf / .png
tests/              offline unit tests + agent-wiring test
docs/               technical documentation, architecture diagram
scripts/            regenerate sample data / diagram (dev only)
```

## Notes

* Windows: the console output uses arrows/emoji; the CLI switches stdout to UTF-8 automatically.
* The unzipped folder may be called `agenda-agents` or `agenda-agents-main` (GitHub download): run all commands from inside it.

* With Azure, `OPENAI_DEPLOYMENT_NAME` is the model used (the deployment name). Azure mode uses the Chat Completions API and disables SDK tracing.
* With plain OpenAI, runs are traced to the OpenAI Traces dashboard (SDK feature).
* Never commit `.env`, `token.json` or `credentials.json` (already in `.gitignore`).
* Evidence of a live run: `docs/demo_transcript.txt` and `docs/screenshots/`.