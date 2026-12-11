"""Language detection + a small rule-based intent engine.

This is the free/no-API-key fallback. When an LLM key is configured the bot
uses the LLM agent instead, but these rules are still used if the API fails.
"""
import re

import db
import i18n

# Unicode script ranges for the languages we care about.
SCRIPTS = {
    "ta": "\u0B80-\u0BFF",   # Tamil
    "hi": "\u0900-\u097F",   # Devanagari (Hindi / Marathi)
    "te": "\u0C00-\u0C7F",   # Telugu
    "kn": "\u0C80-\u0CFF",   # Kannada
    "ml": "\u0D00-\u0D7F",   # Malayalam
    "bn": "\u0980-\u09FF",   # Bengali
    "gu": "\u0A80-\u0AFF",   # Gujarati
    "pa": "\u0A00-\u0A7F",   # Gurmukhi
}

# Romanised hints (people often type Tamil/Hindi in English letters).
ROMAN_HINTS = {
    "ta": ["evlo", "ethana", "etthana", "enga", "irukku", "iruku", "kaali", "vaadagai", "vadagai", "yaaru", "podu", "padukkai"],
    "hi": ["kitne", "kitni", "khali", "khaali", "kab", "kiraya", "kirya", "kaun", "batao", "bata", "kamra", "bhara", "paisa"],
}


def detect_lang(text: str) -> str:
    text = text or ""
    best, best_count = "en", 0
    for lang, rng in SCRIPTS.items():
        count = len(re.findall(f"[{rng}]", text))
        if count > best_count:
            best, best_count = lang, count
    if best_count:
        return best

    lowered = text.lower()
    tokens = set(re.findall(r"[a-z]+", lowered))
    best, best_count = "en", 0
    for lang, words in ROMAN_HINTS.items():
        count = sum(1 for word in words if word in tokens)
        if count > best_count:
            best, best_count = lang, count
    return best


# --------------------------------------------------------------------------
# intent keywords
# --------------------------------------------------------------------------
TENANT_WORDS = ["tenant", "tenants", "வாடகையாள", "குடியிருப்ப", "किरायेदार", "டெனன்ட்"]
RENT_WORDS = ["rent", "due", "unpaid", "not paid", "pending", "வாடகை", "கட்டணம்", "बकाया", "किराया", "भुगतान", "पैसा", "किराया"]
VACATING_WORDS = ["vacat", "leav", "move out", "move-out", "வெளியேற", "காலி செய்", "खाली कर", "छोड़", "जाने"]
VACANT_WORDS = ["vacant", "available", "free", "காலி", "खाली", "उपलब्ध", "khali", "khaali", "kaali"]
OCCUPIED_WORDS = ["occupied", "full", "நிரம்ப", "भरे", "भरा", "occupy"]
LIST_WORDS = ["which", "list", "show", "names", "number", "காட்டு", "எவை", "எந்த", "பட்டியல்", "कौन", "दिखा", "सूची", "नंबर"]
STATS_WORDS = [
    "how many bed", "how many beds", "total bed", "total beds", "occupancy",
    "summary", "overview", "stats", "position", "status of the pg",
    "எத்தனை படுக்கை", "மொத்த", "कितने बेड", "कितनी बेड", "कुल बेड", "हालत", "स्थिति", "सारांश",
]


def _has(text: str, words) -> bool:
    return any(word in text for word in words)


def detect_intent(text: str) -> str:
    text = (text or "").lower()
    if _has(text, TENANT_WORDS):
        return "tenants"
    if _has(text, RENT_WORDS):
        return "rent"
    if _has(text, VACATING_WORDS):
        return "vacating"
    if _has(text, VACANT_WORDS) and _has(text, LIST_WORDS):
        return "vacant_list"
    if _has(text, OCCUPIED_WORDS) and _has(text, LIST_WORDS):
        return "occupied_list"
    if _has(text, STATS_WORDS):
        return "stats"
    if _has(text, VACANT_WORDS):
        return "stats"  # "is there a vacant bed?" -> numbers are the useful reply
    return "unknown"


# --------------------------------------------------------------------------
# renderers
# --------------------------------------------------------------------------
def _money(value) -> str:
    if value in (None, ""):
        return "—"
    try:
        return f"₹{int(float(value)):,}"
    except (TypeError, ValueError):
        return f"₹{value}"


def _stats_text(lang: str) -> str:
    data = db.stats()
    return i18n.t(
        lang,
        "stats",
        total=data["beds_total"],
        vacant=data["beds_vacant"],
        occupied=data["beds_occupied"],
        tenants=data["active_tenants"],
        due=data["rent_overdue"],
        soon=data["vacating_30d"],
    )


def report_intent(text: str) -> str:
    """Pick which report best matches the request (used for table/PDF output)."""
    text = (text or "").lower()
    if _has(text, VACATING_WORDS):
        return "vacating"
    if _has(text, RENT_WORDS):
        return "rent"
    if _has(text, OCCUPIED_WORDS):
        return "occupied_list"
    if _has(text, VACANT_WORDS):
        return "vacant_list"
    if _has(text, TENANT_WORDS):
        return "tenants"
    return "stats"


def answer(text: str) -> tuple[str, str]:
    """Return (reply_text, detected_language)."""
    lang = detect_lang(text)
    intent = detect_intent(text)

    if intent == "stats":
        return _stats_text(lang), lang

    if intent == "vacant_list":
        beds = db.list_beds("vacant")
        if not beds:
            return i18n.t(lang, "none"), lang
        lines = "\n".join(f"• {bed['label']}" for bed in beds)
        return i18n.t(lang, "vacant", n=len(beds), lines=lines), lang

    if intent == "occupied_list":
        beds = db.list_beds("occupied")
        if not beds:
            return i18n.t(lang, "none"), lang
        lines = "\n".join(f"• {bed['label']} — {bed['tenant'] or '—'}" for bed in beds)
        return i18n.t(lang, "occupied", n=len(beds), lines=lines), lang

    if intent == "tenants":
        tenants = db.list_tenants()
        if not tenants:
            return i18n.t(lang, "none"), lang
        lines = "\n".join(
            f"• {tenant['name']} — {tenant['bed'] or 'no bed'} — {_money(tenant['rent_amount'])}"
            for tenant in tenants
        )
        return i18n.t(lang, "tenants", n=len(tenants), lines=lines), lang

    if intent == "rent":
        rows = db.rent_report()
        if not rows:
            return i18n.t(lang, "none"), lang
        lines = "\n".join(
            f"• {row['name']} ({row['bed'] or '—'}) — {_money(row['rent'])} "
            f"— due {row['due_date']} · {row['days_overdue']}d"
            for row in rows
        )
        return i18n.t(lang, "rent", n=len(rows), lines=lines), lang

    if intent == "vacating":
        rows = db.vacating_report(60)
        if not rows:
            return i18n.t(lang, "none"), lang
        lines = "\n".join(
            f"• {row['name']} ({row['bed'] or '—'}) — {row['vacating_date']} "
            f"({row['days_left']}d)"
            for row in rows
        )
        return i18n.t(lang, "vacating", n=len(rows), lines=lines), lang

    return i18n.t(lang, "fallback"), lang
