"""Regenerate data/sample_schedule.pdf and data/sample_schedule.png (needs: pip install reportlab)."""
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).resolve().parent.parent / "data"
ROWS = [
    ["Day", "Time", "Course / Activity", "Room", "Weeks"],
    ["Monday", "09:00 - 12:00", "Applied AI: Industrial Perspectives", "Campus Bruges A1.02", "all"],
    ["Monday", "13:30 - 15:30", "Machine Learning (Lecture)", "B2.10", "all"],
    ["Tuesday", "10:00 - 12:00", "Deep Learning (Lab)", "Lab C0.05", "all"],
    ["Tuesday", "17:30 - 19:00", "Statistics Tutorial", "A1.15", "all"],
    ["Wednesday", "08:30 - 10:30", "Data Engineering (Lecture)", "B2.11", "all"],
    ["Wednesday", "14:00 - 16:00", "Machine Learning (Lab)", "Lab C0.05", "all"],
    ["Wednesday", "18:00 - 19:30", "Soccer Practice", "Sports Hall", "all"],
    ["Thursday", "09:00 - 11:00", "Business Strategy for AI", "A2.01", "all"],
    ["Thursday", "13:00 - 15:00", "NLP Seminar", "B1.03", "all"],
    ["Friday", "10:00 - 12:00", "Project Work", "Lab C0.07", "all"],
    ["Friday", "14:00 - 16:00", "Guest Lecture: AI in Industry", "Auditorium", "3-6"],
]

doc = SimpleDocTemplate(str(OUT / "sample_schedule.pdf"), pagesize=A4, title="Weekly timetable")
styles = getSampleStyleSheet()
table = Table(ROWS, colWidths=[75, 85, 190, 95, 45], repeatRows=1)
table.setStyle(TableStyle([
    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#3B2A6B")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"), ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F1EEF8")]),
    ("FONTSIZE", (0, 0), (-1, -1), 9), ("TOPPADDING", (0, 0), (-1, -1), 6), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
]))
doc.build([Paragraph("Advanced Master AI - Weekly Timetable (Semester 2)", styles["Title"]),
           Paragraph("Student: J. Peeters &nbsp;|&nbsp; Programme: AI in Business and Industry", styles["Normal"]),
           Spacer(1, 14), table, Spacer(1, 10),
           Paragraph("Weeks: 'all' = every teaching week of the term. 'Soccer Practice' is a personal activity.", styles["Italic"])])

import pdfplumber
with pdfplumber.open(OUT / "sample_schedule.pdf") as pdf:
    pdf.pages[0].to_image(resolution=130).original.convert("RGB").save(OUT / "sample_schedule.png")
print("written:", [p.name for p in OUT.iterdir()])
