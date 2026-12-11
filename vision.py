"""Photo OCR: read a page from the owner's handwritten register.

Uses Groq's multimodal Qwen model (free tier) to turn a photo into
structured tenant rows.
"""
import base64
import json
import os

import httpx

import config

PROMPT = """You are reading a page from a paying-guest (PG) hostel owner's register.
The page may be handwritten or printed. It usually lists tenants with details such as
name, phone, room/bed number, rent, advance, joining date, vacating date, workplace.

Extract EVERY tenant row you can see.

Return ONLY valid JSON (no markdown, no explanation) in exactly this shape:
{"entries":[{
  "name": "tenant name",
  "phone": "phone number or null",
  "emergency_contact": "number or null",
  "workplace": "company or null",
  "work_location": "area or null",
  "location": "home town or null",
  "agreed_days": 30,
  "rent_amount": 6000,
  "advance_amount": null,
  "advance_status": "paid | pending | partial or null",
  "join_date": "YYYY-MM-DD or null",
  "vacating_date": "YYYY-MM-DD or null",
  "bed": "bed / room label like R1-B1, or null",
  "notes": "anything else or null"
}]}

Rules:
- Never invent values. Use null when a field is not written on the page.
- Keep names exactly as written.
- Amounts are numbers in Indian rupees.
- Dates: convert to YYYY-MM-DD when clear; otherwise null.
- If the page has no tenant rows, return {"entries": []}.
"""


def _mime(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    return {
        ".png": "image/png",
        ".webp": "image/webp",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
    }.get(ext, "image/jpeg")


def _parse_json(text: str) -> dict:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("The photo reader did not return JSON")
    return json.loads(text[start:end + 1])


def extract_entries(path: str) -> list[dict]:
    """Read the photo and return a list of tenant dicts."""
    if not config.GROQ_API_KEY:
        raise RuntimeError("Photo reading needs GROQ_API_KEY in .env")

    with open(path, "rb") as image:
        encoded = base64.b64encode(image.read()).decode()

    payload = {
        "model": config.GROQ_VISION_MODEL,
        "temperature": 0,
        "max_tokens": 1600,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{_mime(path)};base64,{encoded}"},
                    },
                ],
            }
        ],
    }

    response = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {config.GROQ_API_KEY}"},
        json=payload,
        timeout=180,
    )
    response.raise_for_status()
    content = response.json()["choices"][0]["message"].get("content") or ""
    data = _parse_json(content)
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise ValueError("The photo reader returned no entries")
    return [
        entry for entry in entries
        if isinstance(entry, dict) and str(entry.get("name") or "").strip()
    ]
