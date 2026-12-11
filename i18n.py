"""Tiny translation table for the rule-based fallback (no LLM key needed).

Languages: English (en), Tamil (ta), Hindi (hi).
Anything else falls back to English - the LLM path replies in the user's
language automatically, so this table only matters for offline/free mode.
"""

LANG_NAMES = {
    "en": "English",
    "ta": "Tamil",
    "hi": "Hindi",
    "te": "Telugu",
    "kn": "Kannada",
    "ml": "Malayalam",
    "bn": "Bengali",
    "mr": "Marathi",
    "gu": "Gujarati",
    "pa": "Punjabi",
}

T = {
    "en": {
        "stats": (
            "🏠 Beds: {total} total · {vacant} vacant · {occupied} occupied\n"
            "👥 Active tenants: {tenants}\n"
            "💰 Rent overdue: {due}\n"
            "🚪 Vacating in 30 days: {soon}"
        ),
        "vacant": "🟢 Vacant beds ({n}):\n{lines}",
        "occupied": "🔴 Occupied beds ({n}):\n{lines}",
        "tenants": "👥 Active tenants ({n}):\n{lines}",
        "rent": "💰 Rent overdue ({n}):\n{lines}",
        "vacating": "🚪 Vacating soon ({n}):\n{lines}",
        "none": "✅ Nothing to show right now.",
        "done": "✅ Done: {detail}",
        "cancelled": "Okay, cancelled.",
        "failed": "⚠️ Couldn't do it: {error}",
        "photo_fail": "📸 Sorry, I couldn't read that photo. Please send a clearer picture.",
        "photo_empty": "📸 I read the photo but found no tenant entries.",
        "confirm_import": "📸 I read {n} entries: {names}. Add/update them?",
        "done_many": "✅ Done: {n} entries saved — {names}",
        "fallback": (
            "I can help with beds, tenants, rent and vacating dates.\n"
            "Try: “How many beds are vacant?” or “Who hasn’t paid rent?”"
        ),
    },
    "ta": {
        "stats": (
            "🏠 மொத்த படுக்கைகள்: {total} · காலி: {vacant} · நிரம்பியவை: {occupied}\n"
            "👥 தங்கியிருப்பவர்கள்: {tenants}\n"
            "💰 நிலுவை வாடகை: {due}\n"
            "🚪 30 நாட்களில் காலி: {soon}"
        ),
        "vacant": "🟢 காலி படுக்கைகள் ({n}):\n{lines}",
        "occupied": "🔴 நிரம்பிய படுக்கைகள் ({n}):\n{lines}",
        "tenants": "👥 தங்கியிருப்பவர்கள் ({n}):\n{lines}",
        "rent": "💰 நிலுவை வாடகை ({n}):\n{lines}",
        "vacating": "🚪 விரைவில் காலி செய்பவர்கள் ({n}):\n{lines}",
        "none": "✅ இப்போது எதுவும் இல்லை.",
        "done": "✅ முடிந்தது: {detail}",
        "cancelled": "சரி, ரத்து செய்யப்பட்டது.",
        "failed": "⚠️ முடியவில்லை: {error}",
        "photo_fail": "📸 மன்னிக்கவும், அந்தப் படத்தைப் படிக்க முடியவில்லை. தெளிவான படம் அனுப்புங்கள்.",
        "photo_empty": "📸 படத்தைப் படித்தேன், ஆனால் வாடகையாளர் விவரங்கள் இல்லை.",
        "confirm_import": "📸 {n} பதிவுகள் படித்தேன்: {names}. சேர்க்கவா?",
        "done_many": "✅ முடிந்தது: {n} பதிவுகள் சேமிக்கப்பட்டன — {names}",
        "fallback": (
            "படுக்கைகள், வாடகையாளர்கள், வாடகை, காலி தேதி பற்றி கேளுங்கள்.\n"
            "உதா: “எத்தனை படுக்கைகள் காலி?”"
        ),
    },
    "hi": {
        "stats": (
            "🏠 कुल बेड: {total} · खाली: {vacant} · भरे: {occupied}\n"
            "👥 किरायेदार: {tenants}\n"
            "💰 बकाया किराया: {due}\n"
            "🚪 30 दिन में खाली: {soon}"
        ),
        "vacant": "🟢 खाली बेड ({n}):\n{lines}",
        "occupied": "🔴 भरे बेड ({n}):\n{lines}",
        "tenants": "👥 किरायेदार ({n}):\n{lines}",
        "rent": "💰 बकाया किराया ({n}):\n{lines}",
        "vacating": "🚪 जल्द खाली होने वाले ({n}):\n{lines}",
        "none": "✅ अभी कुछ नहीं है।",
        "done": "✅ हो गया: {detail}",
        "cancelled": "ठीक है, रद्द कर दिया।",
        "failed": "⚠️ नहीं हो सका: {error}",
        "photo_fail": "📸 माफ़ करें, वह फ़ोटो पढ़ नहीं सका। साफ़ फ़ोटो भेजें।",
        "photo_empty": "📸 फ़ोटो पढ़ी, लेकिन कोई किरायेदार एंट्री नहीं मिली।",
        "confirm_import": "📸 मुझे {n} एंट्री मिलीं: {names}. जोड़ दूं?",
        "done_many": "✅ हो गया: {n} एंट्री सेव हुईं — {names}",
        "fallback": (
            "बेड, किरायेदार, किराया और खाली होने की तारीख पूछें।\n"
            "जैसे: “कितने बेड खाली हैं?”"
        ),
    },
}


def t(lang: str, key: str, **kwargs) -> str:
    table = T.get(lang) or T["en"]
    template = table.get(key) or T["en"][key]
    return template.format(**kwargs)
