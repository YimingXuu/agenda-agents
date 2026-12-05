"""Schedule extraction: PDF text/tables (pdfplumber) and screenshots (vision model).

The *Parsing Agent* uses these as tools. For well-formed timetable tables a deterministic
parser pre-computes ``suggested_entries``; the agent still validates/corrects them
(and handles messy layouts the deterministic parser cannot read)."""
from __future__ import annotations

import base64
import io
import re
from pathlib import Path
from typing import Any

from .models import WEEKDAYS, parse_hhmm, weekday_index

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
TIME_RE = re.compile(r"(\d{1,2})\s*[:h.]\s*(\d{2})\s*(?:-|–|—|to|tot)\s*(\d{1,2})\s*[:h.]\s*(\d{2})", re.I)
DAY_RE = re.compile(r"\b(mon|tue|wed|thu|fri|sat|sun)[a-z]*\b", re.I)

CATEGORY_KEYWORDS = [
    ("sport", ["soccer", "football", "gym", "practice", "training", "swim", "tennis", "run", "yoga", "volley"]),
    ("lab", ["lab", "practical", "workshop"]),
    ("tutorial", ["tutorial", "exercise", "recitation"]),
    ("seminar", ["seminar", "guest lecture", "colloquium"]),
    ("lecture", ["lecture", "course", "class", "theory"]),
]


def guess_category(title: str) -> str:
    t = title.lower()
    for cat, words in CATEGORY_KEYWORDS:
        if any(w in t for w in words):
            return cat
    return "other"


def parse_weeks(text: str) -> tuple[int, int]:
    """'1-13' -> (1, 13); '5' -> (5, 5); '', 'all' -> (0, 0) meaning the whole term."""
    t = (text or "").strip().lower()
    m = re.match(r"^(\d+)\s*[-–—]\s*(\d+)$", t)
    if m:
        return int(m.group(1)), int(m.group(2))
    if t.isdigit():
        return int(t), int(t)
    return 0, 0


def _clean(cell: Any) -> str:
    return " ".join(str(cell or "").split())


def parse_timetable_rows(rows: list[list[Any]]) -> list[dict[str, Any]]:
    """Deterministically turn table rows (Day | Time | Activity | Location | Weeks) into entries."""
    entries: list[dict[str, Any]] = []
    col = {"day": 0, "time": 1, "title": 2, "location": 3, "weeks": 4}
    for raw in rows:
        cells = [_clean(c) for c in raw]
        if not any(cells):
            continue
        low = [c.lower() for c in cells]
        if any(c.startswith("day") for c in low) and any("time" in c or "hour" in c for c in low):
            for i, c in enumerate(low):  # header row -> map columns by name
                if c.startswith("day"):
                    col["day"] = i
                elif "time" in c or "hour" in c:
                    col["time"] = i
                elif any(k in c for k in ("course", "activity", "subject", "title", "event")):
                    col["title"] = i
                elif any(k in c for k in ("room", "location", "where", "venue")):
                    col["location"] = i
                elif "week" in c:
                    col["weeks"] = i
            continue

        def get(name: str) -> str:
            i = col[name]
            return cells[i] if i < len(cells) else ""

        dm, tm = DAY_RE.search(get("day")), TIME_RE.search(get("time"))
        if not (dm and tm and get("title")):
            continue
        wf, wt = parse_weeks(get("weeks"))
        entries.append({
            "title": get("title"),
            "weekday": WEEKDAYS[weekday_index(dm.group(0))],
            "start_time": f"{int(tm.group(1)):02d}:{tm.group(2)}",
            "end_time": f"{int(tm.group(3)):02d}:{tm.group(4)}",
            "location": get("location"),
            "category": guess_category(get("title")),
            "notes": "",
            "week_from": wf,
            "week_to": wt,
        })
    return entries


def _resolve(path: str) -> Path:
    p = Path(path).expanduser()
    if not p.exists():
        raise FileNotFoundError(f"File not found: {path}")
    return p


def extract_pdf(path: str) -> dict[str, Any]:
    """Text + tables from a PDF. ``needs_vision`` is True for scanned/empty PDFs."""
    import pdfplumber

    p = _resolve(path)
    texts, rows = [], []
    with pdfplumber.open(p) as pdf:
        for page in pdf.pages:
            texts.append(page.extract_text() or "")
            for table in page.extract_tables():
                rows.extend(table)
        n_pages = len(pdf.pages)
    text = "\n".join(texts).strip()
    suggested = parse_timetable_rows(rows)
    return {
        "source": "pdf", "file": str(p), "pages": n_pages, "text": text,
        "suggested_entries": suggested,
        "needs_vision": len(text) < 40,
        "hint": ("Suggested entries come from a deterministic table parser. Verify them against 'text'. "
                 "If empty, build entries yourself from 'text'."),
    }


def _image_to_data_url(path: Path) -> str:
    from PIL import Image

    img = Image.open(path).convert("RGB")
    img.thumbnail((2000, 2000))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _pdf_pages_to_data_urls(path: Path, max_pages: int = 8) -> list[str]:
    import pdfplumber

    urls = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages[:max_pages]:
            buf = io.BytesIO()
            page.to_image(resolution=150).original.convert("RGB").save(buf, format="PNG")
            urls.append("data:image/png;base64," + base64.b64encode(buf.getvalue()).decode())
    return urls


VISION_PROMPT = (
    "Transcribe this class timetable/schedule faithfully as a Markdown table with the columns "
    "Day | Start | End | Activity | Location | Weeks. Use 24h times (HH:MM). One row per class/activity. "
    "Write 'all' in Weeks if not stated. Do NOT invent anything that is not visible. If something is "
    "unreadable write '?'. After the table, add a short 'Notes' list for anything unusual "
    "(week ranges, cancelled classes, legends)."
)


async def extract_with_vision(path: str, model: str, client) -> dict[str, Any]:
    """Screenshot / scanned PDF -> Markdown transcription using a vision-capable model
    (Chat Completions API: works with both Azure OpenAI and OpenAI)."""
    p = _resolve(path)
    urls = _pdf_pages_to_data_urls(p) if p.suffix.lower() == ".pdf" else [_image_to_data_url(p)]
    content: list[dict[str, Any]] = [{"type": "text", "text": VISION_PROMPT}]
    content += [{"type": "image_url", "image_url": {"url": u}} for u in urls]
    resp = await client.chat.completions.create(model=model, messages=[{"role": "user", "content": content}])
    return {
        "source": "vision", "file": str(p), "text": resp.choices[0].message.content or "", "suggested_entries": [],
        "hint": "This is a model transcription. Convert the table rows into entries; times are 24h.",
    }


async def extract_source(path: str, vision_model: str, client, force_vision: bool = False) -> dict[str, Any]:
    """Route by file type: text PDF -> pdfplumber; image / scanned PDF -> vision."""
    p = _resolve(path)
    if p.suffix.lower() in IMAGE_EXT:
        return await extract_with_vision(path, vision_model, client)
    if p.suffix.lower() == ".pdf":
        if force_vision:
            return await extract_with_vision(path, vision_model, client)
        result = extract_pdf(path)
        if result["needs_vision"]:
            return await extract_with_vision(path, vision_model, client)
        return result
    if p.suffix.lower() in {".txt", ".md", ".csv"}:
        return {"source": "text", "file": str(p), "text": p.read_text(encoding="utf-8", errors="replace"),
                "suggested_entries": []}
    raise ValueError(f"Unsupported file type: {p.suffix}. Use PDF, PNG/JPG, or TXT.")
