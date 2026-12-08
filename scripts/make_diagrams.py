"""Regenerate docs/architecture.png (needs: pip install matplotlib)."""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

OUT = Path(__file__).resolve().parent.parent / "docs"
fig, ax = plt.subplots(figsize=(13, 9), dpi=170)
ax.set_xlim(0, 13); ax.set_ylim(0, 8.9); ax.axis("off")

PURPLE, ORANGE, GREY, GREEN = "#3B2A6B", "#F28C28", "#6B7280", "#2E7D5B"

def box(cx, cy, w, h, title, sub="", fc="#EEEAF8", ec=PURPLE, tc=PURPLE):
    ax.add_patch(FancyBboxPatch((cx - w / 2, cy - h / 2), w, h, boxstyle="round,pad=0.02,rounding_size=0.12", fc=fc, ec=ec, lw=1.8))
    ax.text(cx, cy + (0.17 if sub else 0), title, ha="center", va="center", fontsize=11.5, fontweight="bold", color=tc)
    if sub:
        ax.text(cx, cy - 0.2, sub, ha="center", va="center", fontsize=8, color=GREY, linespacing=1.3)

def arrow(p, q, label="", rad=0.0, color=PURPLE, ls="-", lx=0, ly=0):
    ax.add_patch(FancyArrowPatch(p, q, arrowstyle="-|>", mutation_scale=14, lw=1.6, color=color, ls=ls, connectionstyle=f"arc3,rad={rad}"))
    if label:
        ax.text((p[0] + q[0]) / 2 + lx, (p[1] + q[1]) / 2 + ly, label, fontsize=8, color=color, ha="center", va="center",
                bbox=dict(fc="white", ec="none", pad=1))

box(6.5, 8.4, 2.6, 0.7, "Student (CLI)", "chat · /events · /export", fc="#FFF4E5", ec=ORANGE, tc="#B35F00")
box(6.5, 7.0, 3.8, 0.95, "Concierge Agent", "router · tools: list_events, calendar_overview")
box(2.6, 5.3, 3.8, 1.05, "Parsing Agent", "extract_schedule_source · stage_schedule")
box(10.2, 5.3, 3.8, 1.05, "Change Management Agent", "find_calendar_events · propose_change")
box(6.5, 3.5, 3.9, 1.05, "Conflict Evaluation Agent", "check_staged_events · check_pending_change", fc="#FDECEC", ec="#B42318", tc="#B42318")
box(2.6, 1.85, 3.8, 1.05, "Resolution Agent", "suggest_alternative_slots · suggest_blocker_moves\nmove_blocking_event · revise_pending_change", fc="#EAF6F0", ec=GREEN, tc=GREEN)
box(10.2, 1.85, 3.8, 1.05, "Calendar Agent", "commit_staged_events · commit_pending_change\nexport_calendar_ics   (only writer)", fc="#EAF1FB", ec="#1D4ED8", tc="#1D4ED8")

arrow((6.5, 8.05), (6.5, 7.48), "request", lx=0.45)
arrow((5.5, 6.52), (3.4, 5.83), "handoff", lx=-0.55, ly=0.1)
arrow((7.5, 6.52), (9.6, 5.83), "handoff", lx=0.55, ly=0.1)
arrow((3.6, 4.77), (5.3, 4.03), "staged import", lx=-0.7, ly=0.1)
arrow((9.4, 4.77), (7.7, 4.03), "pending change", lx=0.7, ly=0.1)
arrow((5.3, 2.97), (3.9, 2.38), "conflict", lx=-0.5, ly=-0.05, color="#B42318")
arrow((7.7, 2.97), (9.1, 2.38), "clean", lx=0.45, ly=-0.05, color=GREEN)
arrow((1.7, 2.38), (4.55, 3.4), "re-validate chosen slot", rad=-0.35, lx=-0.95, ly=0.5, color=GREEN, ls="--")
arrow((4.5, 1.6), (8.3, 1.6), "user accepts overlap", color=GREY, ls="--", ly=-0.22)
ax.plot([8.4, 12.75, 12.75], [7.0, 7.0, 1.85], color=GREY, ls=":", lw=1.6)
arrow((12.75, 1.85), (12.12, 1.85), "", color=GREY, ls=":")
ax.text(12.75, 4.4, "export / direct actions", rotation=90, fontsize=8, color=GREY, ha="center", va="center", bbox=dict(fc="white", ec="none", pad=1))

# tool / backend layer
ax.add_patch(FancyBboxPatch((0.4, 0.1), 12.2, 0.85, boxstyle="round,pad=0.02,rounding_size=0.1", fc="#F3F4F6", ec=GREY, lw=1.2))
ax.text(6.5, 0.73, "Shared run context (AgendaContext): staged events · pending change · config · backend", ha="center", fontsize=9.5, fontweight="bold", color="#374151")
ax.text(6.5, 0.35, "tools.py (@function_tool)  →  services.py / conflicts.py / extraction.py (deterministic)  →  CalendarBackend: Local JSON · Google Calendar · .ics export",
        ha="center", fontsize=8.8, color="#374151")
for x in (2.6, 10.2):
    arrow((x, 1.3), (x, 0.97), "", color=GREY, ls=":")
fig.savefig(OUT / "architecture.png", bbox_inches="tight", facecolor="white")
print("ok")
