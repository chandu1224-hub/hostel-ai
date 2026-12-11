"""Report builder: detects "send as text / table / PDF" requests and renders
the requested report from the database.
"""
import os
import re
import tempfile
from datetime import date

import db

FONT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fonts")
_FONTS = [
    ("Noto", "NotoSans-Regular.ttf"),
    ("NotoTamil", "NotoSansTamil-Regular.ttf"),
    ("NotoDeva", "NotoSansDevanagari-Regular.ttf"),
    ("NotoTelugu", "NotoSansTelugu-Regular.ttf"),
    ("NotoKannada", "NotoSansKannada-Regular.ttf"),
    ("NotoMalayalam", "NotoSansMalayalam-Regular.ttf"),
]
_FALLBACKS = ["NotoTamil", "NotoDeva", "NotoTelugu", "NotoKannada", "NotoMalayalam"]

# --------------------------------------------------------------------------
# output format detection
# --------------------------------------------------------------------------
PDF_WORDS = ["pdf", "document", "doc file", "பிடிஎஃப்", "ஆவணம்", "கோப்பு", "पीडीएफ", "फाइल", "दस्तावेज", "डॉक्यूमेंट"]
TABLE_WORDS = ["table", "tabular", "அட்டவணை", "டேபிள்", "टेबल", "सारणी", "तालिका"]
TEXT_WORDS = [
    "as text", "in text", "text format", "text me", "type it", "not voice",
    "no voice", "send text", "as a message", "in message", "as message",
    "message only", "only message", "plain text",
    "எழுத்தில்", "உரையாக", "டெக்ஸ்ட்", "மெசேஜ்", "குரல் வேண்டாம்",
    "टेक्स्ट", "लिखकर", "मैसेज", "आवाज़ नहीं", "लिखित",
]
# These always mean "just give me text", even if PDF/table words appear too.
STRONG_TEXT = [
    "only text", "text only", "only as text", "as text only", "just text",
    "in text only", "no audio", "no voice", "not voice", "without audio",
    "without voice", "no sound",
    "குரல் வேண்டாம்", "ஆடியோ வேண்டாம்", "எழுத்தில் மட்டும்",
    "आवाज़ नहीं", "वॉइस नहीं", "ऑडियो नहीं", "सिर्फ टेक्स्ट", "केवल टेक्स्ट",
    "टेक्स्ट में ही",
]

_NEG_PREFIX_RE = re.compile(
    r"(?:no|not|don'?t|do not|without|avoid|skip|instead of|don'?t want|do not want|"
    r"not need|no need for)\s+(?:a\s+|an\s+|the\s+)?$"
)
_NEG_AFTER = ["வேண்டாம்", "வேண்டா", "இல்லை", "नहीं", "मत", "बिना"]


def _requested(low: str, words: list[str]) -> bool:
    """True if one of the words appears and is not negated ("no pdf", "pdf வேண்டாம்")."""
    for word in words:
        start = 0
        while True:
            index = low.find(word, start)
            if index < 0:
                break
            prefix = low[max(0, index - 28):index]
            suffix = low[index + len(word):index + len(word) + 12]
            negated = bool(_NEG_PREFIX_RE.search(prefix)) or any(
                token in suffix for token in _NEG_AFTER
            )
            if not negated:
                return True
            start = index + len(word)
    return False


def _negated_mention(low: str, words: list[str]) -> bool:
    for word in words:
        index = low.find(word)
        while index >= 0:
            prefix = low[max(0, index - 28):index]
            suffix = low[index + len(word):index + len(word) + 12]
            if _NEG_PREFIX_RE.search(prefix) or any(
                token in suffix for token in _NEG_AFTER
            ):
                return True
            index = low.find(word, index + len(word))
    return False


def detect_output(text: str) -> str | None:
    """Return 'pdf', 'table', 'text' or None (normal reply)."""
    low = (text or "").lower()
    if _requested(low, PDF_WORDS):
        return "pdf"
    if _requested(low, TABLE_WORDS):
        return "table"
    if any(phrase in low for phrase in STRONG_TEXT) or _requested(low, TEXT_WORDS):
        return "text"
    # "I don't want a PDF" -> the owner wants text, not a document.
    if _negated_mention(low, PDF_WORDS) or _negated_mention(low, TABLE_WORDS):
        return "text"
    return None


# --------------------------------------------------------------------------
# labels
# --------------------------------------------------------------------------
LABELS = {
    "en": {
        "title_stats": "PG Summary",
        "title_vacant": "Vacant Beds",
        "title_occupied": "Occupied Beds",
        "title_tenants": "Active Tenants",
        "title_rent": "Overdue Rent",
        "title_vacating": "Upcoming Vacating",
        "item": "Item", "value": "Value",
        "bed": "Bed", "room": "Room", "rent": "Rent", "tenant": "Tenant",
        "name": "Name", "advance": "Advance", "next_due": "Next due",
        "due_date": "Due date", "days_late": "Days late",
        "vac_date": "Vacating date", "days_left": "Days left",
        "total_beds": "Total beds", "vacant": "Vacant", "occupied": "Occupied",
        "active": "Active tenants", "rent_over": "Rent overdue",
        "vac30": "Vacating in 30 days", "generated": "Generated",
    },
    "ta": {
        "title_stats": "பி.ஜி சுருக்கம்",
        "title_vacant": "காலி படுக்கைகள்",
        "title_occupied": "நிரம்பிய படுக்கைகள்",
        "title_tenants": "தங்கியிருக்கும் வாடகையாளர்கள்",
        "title_rent": "நிலுவை வாடகை",
        "title_vacating": "விரைவில் காலி செய்பவர்கள்",
        "item": "விவரம்", "value": "எண்ணிக்கை",
        "bed": "படுக்கை", "room": "அறை", "rent": "வாடகை", "tenant": "வாடகையாளர்",
        "name": "பெயர்", "advance": "முன்பணம்", "next_due": "அடுத்த தவணை",
        "due_date": "தவணை தேதி", "days_late": "தாமத நாட்கள்",
        "vac_date": "காலி தேதி", "days_left": "மீதமுள்ள நாட்கள்",
        "total_beds": "மொத்த படுக்கைகள்", "vacant": "காலி", "occupied": "நிரம்பியது",
        "active": "தங்கியிருப்பவர்கள்", "rent_over": "நிலுவை வாடகை",
        "vac30": "30 நாட்களில் காலி", "generated": "உருவாக்கப்பட்டது",
    },
    "hi": {
        "title_stats": "पीजी सारांश",
        "title_vacant": "खाली बेड",
        "title_occupied": "भरे बेड",
        "title_tenants": "सक्रिय किरायेदार",
        "title_rent": "बकाया किराया",
        "title_vacating": "जल्द खाली होने वाले",
        "item": "विवरण", "value": "संख्या",
        "bed": "बेड", "room": "कमरा", "rent": "किराया", "tenant": "किरायेदार",
        "name": "नाम", "advance": "एडवांस", "next_due": "अगली तारीख",
        "due_date": "देय तिथि", "days_late": "देरी के दिन",
        "vac_date": "खाली होने की तारीख", "days_left": "बचे दिन",
        "total_beds": "कुल बेड", "vacant": "खाली", "occupied": "भरे",
        "active": "सक्रिय किरायेदार", "rent_over": "बकाया किराया",
        "vac30": "30 दिन में खाली", "generated": "बनाया गया",
    },
}


def _label(lang: str, key: str) -> str:
    return (LABELS.get(lang) or LABELS["en"]).get(key) or LABELS["en"][key]


def _money(value) -> str:
    try:
        return f"Rs.{int(float(value)):,}"
    except (TypeError, ValueError):
        return "-"


# --------------------------------------------------------------------------
# report data
# --------------------------------------------------------------------------
def build_report(intent: str, lang: str) -> tuple[str, list[str], list[list[str]]]:
    """Return (title, headers, rows) for one of the report intents."""
    if intent == "vacant_list":
        beds = db.list_beds("vacant")
        rows = [[b["label"], b["room"] or "-", _money(b["rent"])] for b in beds]
        return _label(lang, "title_vacant"), [
            _label(lang, "bed"), _label(lang, "room"), _label(lang, "rent")
        ], rows

    if intent == "occupied_list":
        beds = db.list_beds("occupied")
        rows = [[b["label"], b["tenant"] or "-", _money(b["rent"])] for b in beds]
        return _label(lang, "title_occupied"), [
            _label(lang, "bed"), _label(lang, "tenant"), _label(lang, "rent")
        ], rows

    if intent == "tenants":
        tenants = db.list_tenants()
        rows = [
            [
                t["name"], t["bed"] or "-", _money(t["rent_amount"]),
                (t["advance_status"] or "-").title(), t["next_due"] or "-",
            ]
            for t in tenants
        ]
        return _label(lang, "title_tenants"), [
            _label(lang, "name"), _label(lang, "bed"), _label(lang, "rent"),
            _label(lang, "advance"), _label(lang, "next_due"),
        ], rows

    if intent == "rent":
        rows = [
            [
                r["name"], r["bed"] or "-", _money(r["rent"]),
                r["due_date"], str(r["days_overdue"]),
            ]
            for r in db.rent_report()
        ]
        return _label(lang, "title_rent"), [
            _label(lang, "name"), _label(lang, "bed"), _label(lang, "rent"),
            _label(lang, "due_date"), _label(lang, "days_late"),
        ], rows

    if intent == "vacating":
        rows = [
            [r["name"], r["bed"] or "-", r["vacating_date"], str(r["days_left"])]
            for r in db.vacating_report(60)
        ]
        return _label(lang, "title_vacating"), [
            _label(lang, "name"), _label(lang, "bed"),
            _label(lang, "vac_date"), _label(lang, "days_left"),
        ], rows

    stats = db.stats()
    rows = [
        [_label(lang, "total_beds"), str(stats["beds_total"])],
        [_label(lang, "vacant"), str(stats["beds_vacant"])],
        [_label(lang, "occupied"), str(stats["beds_occupied"])],
        [_label(lang, "active"), str(stats["active_tenants"])],
        [_label(lang, "rent_over"), str(stats["rent_overdue"])],
        [_label(lang, "vac30"), str(stats["vacating_30d"])],
    ]
    return _label(lang, "title_stats"), [_label(lang, "item"), _label(lang, "value")], rows


# --------------------------------------------------------------------------
# plain-text table (for Telegram <pre>)
# --------------------------------------------------------------------------
def text_table(headers: list[str], rows: list[list[str]]) -> str:
    widths = []
    for index, header in enumerate(headers):
        cell_widths = [len(str(row[index])) for row in rows] or [0]
        widths.append(max(len(str(header)), *cell_widths))

    divider = "+" + "+".join("-" * (width + 2) for width in widths) + "+"

    def render(cells) -> str:
        return "| " + " | ".join(
            str(cell).ljust(width) for cell, width in zip(cells, widths)
        ) + " |"

    lines = [divider, render(headers), divider]
    lines += [render(row) for row in rows]
    lines.append(divider)
    return "\n".join(lines)


# --------------------------------------------------------------------------
# PDF
# --------------------------------------------------------------------------
def _new_pdf():
    from fpdf import FPDF

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    available = []
    for family, filename in _FONTS:
        path = os.path.join(FONT_DIR, filename)
        if os.path.exists(path):
            pdf.add_font(family, "", path)
            available.append(family)

    pdf.set_font("Noto" if "Noto" in available else available[0], size=10)
    fallbacks = [family for family in _FALLBACKS if family in available]
    if fallbacks:
        pdf.set_fallback_fonts(fallbacks, exact_match=False)
    try:
        pdf.set_text_shaping(True)
    except Exception:  # noqa: BLE001 - shaping is a bonus, not required
        pass
    return pdf


def build_pdf(intent: str, lang: str) -> str:
    title, headers, rows = build_report(intent, lang)
    pdf = _new_pdf()
    pdf.set_font_size(16)
    pdf.cell(0, 10, text=title, new_x="LMARGIN", new_y="NEXT")
    pdf.set_font_size(9)
    pdf.set_text_color(110, 110, 110)
    pdf.cell(
        0, 6,
        text=f"{_label(lang, 'generated')}: {date.today().isoformat()}",
        new_x="LMARGIN", new_y="NEXT",
    )
    pdf.set_text_color(0, 0, 0)
    pdf.ln(4)
    pdf.set_font_size(10)

    if rows:
        with pdf.table(line_height=7, first_row_as_headings=False) as table:
            head = table.row()
            for header in headers:
                head.cell(str(header))
            for row in rows:
                data_row = table.row()
                for cell in row:
                    data_row.cell(str(cell) if cell is not None else "-")
    else:
        pdf.cell(0, 8, text="-", new_x="LMARGIN", new_y="NEXT")

    filename = f"{intent}_{date.today().isoformat()}.pdf"
    path = os.path.join(tempfile.gettempdir(), filename)
    pdf.output(path)
    return path


def pdf_filename(intent: str) -> str:
    pretty = {
        "stats": "PG_Summary",
        "vacant_list": "Vacant_Beds",
        "occupied_list": "Occupied_Beds",
        "tenants": "Active_Tenants",
        "rent": "Overdue_Rent",
        "vacating": "Upcoming_Vacating",
    }.get(intent, "PG_Report")
    return f"{pretty}_{date.today().isoformat()}.pdf"
