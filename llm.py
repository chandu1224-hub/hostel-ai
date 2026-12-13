"""LLM agent: Gemini first, Groq second, rule-based fallback last.

Both providers have free tiers and support function calling, which lets the
model read and write the SQLite database through the tools in tools.py.
"""
import asyncio
import re
from datetime import date

import httpx

import config
import i18n
import tools

SYSTEM = f"""You are "PG Manager AI", the assistant for a paying-guest (PG) hostel owner in India.

Today's date is {date.today().isoformat()}.

Your job: help the owner track tenants, beds, rent, advances and vacating dates.

Rules:
- Reply in the SAME language as the user's message. Tamil -> Tamil, English -> English, Hindi -> Hindi. Keep responses within these supported languages.
- Never mix languages in one reply. Do not add English translations, glosses or
  bracketed explanations when replying in Tamil.
- Match the user's language exactly: English speech -> English reply; Tamil speech -> Tamil reply; Hindi speech -> Hindi reply.
- Be short and practical: max 8 short lines, use light emojis.
- ALWAYS use the tools to read or change data. Never invent tenants, beds, payments or dates.
- Money in Indian rupees with the ₹ symbol.
- Bed labels look like "R1-B1". A bed is occupied when it has an active tenant.
- "Advance" is the security deposit: paid / pending / partial.
- If a mandatory detail is missing (for example the tenant's name), ask one short
  follow-up question in the user's language instead of guessing.
- When the owner asks for a modification, perform it with the tool and then confirm briefly.
- IMPORTANT: every data-changing tool returns `confirmation_required` on its first call.
  That is normal. When you see it, do NOT claim the change is done. Ask ONE short yes/no
  question in the user's language, showing the proposed action. The system applies the
  change after the owner confirms.
- Only change data when the owner clearly asks for it. Speech-to-text can be noisy, so
  never create a tenant from a vague phrase, a greeting or a question.
- If the user asks something unrelated, gently steer back to PG management.
- The system AUTOMATICALLY attaches one relevant illustration/visual to every
  answer you give — this happens outside your control, after your reply.
  NEVER say you can't generate, draw or create images, and never apologize
  for that. If the owner asks to "see", "show" or "draw" something (a photo,
  a picture, a chart), just answer their underlying question normally (using
  the tools as usual); treat "show me the vacant beds" the same as "how many
  beds are vacant" and answer the data question in words.
"""


def _clean(text: str) -> str | None:
    text = (text or "").strip()
    if not text:
        return None
    # Telegram is sent plain text, so drop markdown markers the model likes.
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\w)\*(.+?)\*(?!\w)", r"\1", text)
    text = text.replace("`", "")
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.M)
    return text.strip() or None


def _language_hint(lang: str | None) -> str:
    if not lang:
        return ""
    name = i18n.LANG_NAMES.get(lang)
    if not name:
        return ""
    return (
        f"\nThe user is communicating in {name}. "
        f"Your entire reply MUST be written in {name} only. "
        f"Do not use any other language."
    )


async def ask(history: list[dict], text: str, lang_hint: str | None = None) -> str | None:
    """Run the agent. Returns a reply or None (caller then uses nlp.answer)."""
    if config.GEMINI_API_KEY:
        try:
            return await _gemini(history, text, lang_hint)
        except Exception as exc:  # noqa: BLE001 - fall through to next provider
            print(f"[llm] gemini failed: {exc}")
    if config.GROQ_API_KEY:
        try:
            return await _groq(history, text, lang_hint)
        except Exception as exc:  # noqa: BLE001
            print(f"[llm] groq failed: {exc}")
    return None


# --------------------------------------------------------------------------
# Google Gemini (generateContent + function calling)
# --------------------------------------------------------------------------
async def _gemini(history: list[dict], text: str, lang_hint: str | None = None) -> str | None:
    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"{config.GEMINI_MODEL}:generateContent"
    )
    headers = {"x-goog-api-key": config.GEMINI_API_KEY}

    contents = [
        {
            "role": "user" if item["role"] == "user" else "model",
            "parts": [{"text": item["text"]}],
        }
        for item in history[-10:]
    ]
    contents.append({"role": "user", "parts": [{"text": text}]})

    payload = {
        "systemInstruction": {"parts": [{"text": SYSTEM + _language_hint(lang_hint)}]},
        "contents": contents,
        "tools": [{"functionDeclarations": tools.TOOLS}],
        "generationConfig": {"temperature": 0.2, "maxOutputTokens": 900},
    }

    async with httpx.AsyncClient(timeout=60) as client:
        for _ in range(6):
            response = await client.post(url, headers=headers, json=payload)
            if response.status_code == 429:  # brief free-tier throttle: wait once
                await asyncio.sleep(2)
                response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
            data = response.json()
            candidates = data.get("candidates") or []
            if not candidates:
                return None
            parts = candidates[0].get("content", {}).get("parts", [])
            calls = [part["functionCall"] for part in parts if "functionCall" in part]

            if not calls:
                return _clean("".join(part.get("text", "") for part in parts))

            contents.append({"role": "model", "parts": parts})
            function_responses = []
            for call in calls:
                result = tools.run_tool(call.get("name", ""), call.get("args") or {})
                function_responses.append(
                    {"functionResponse": {"name": call.get("name", ""), "response": result}}
                )
            contents.append({"role": "user", "parts": function_responses})

    return None


# --------------------------------------------------------------------------
# Groq (OpenAI-compatible chat completions + tool calling)
# --------------------------------------------------------------------------
def _groq_tools() -> list[dict]:
    return [
        {
            "type": "function",
            "function": {
                "name": tool["name"],
                "description": tool["description"],
                "parameters": tool["parameters"],
            },
        }
        for tool in tools.TOOLS
    ]


async def _groq(history: list[dict], text: str, lang_hint: str | None = None) -> str | None:
    messages: list[dict] = [
        {"role": "system", "content": SYSTEM + _language_hint(lang_hint)}
    ]
    for item in history[-10:]:
        messages.append(
            {
                "role": "user" if item["role"] == "user" else "assistant",
                "content": item["text"],
            }
        )
    messages.append({"role": "user", "content": text})

    headers = {"Authorization": f"Bearer {config.GROQ_API_KEY}"}
    payload = {
        "model": config.GROQ_MODEL,
        "messages": messages,
        "tools": _groq_tools(),
        "tool_choice": "auto",
        "temperature": 0.2,
        "max_tokens": 1200,
    }
    if "gpt-oss" in config.GROQ_MODEL:
        payload["reasoning_effort"] = "low"

    async with httpx.AsyncClient(timeout=60) as client:
        for _ in range(6):
            response = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers=headers,
                json=payload,
            )
            if response.status_code == 429:  # brief free-tier throttle: wait once
                await asyncio.sleep(2)
                response = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers=headers,
                    json=payload,
                )
            response.raise_for_status()
            message = response.json()["choices"][0]["message"]
            tool_calls = message.get("tool_calls") or []

            if not tool_calls:
                return _clean(message.get("content"))

            messages.append(
                {
                    "role": "assistant",
                    "content": message.get("content") or "",
                    "tool_calls": tool_calls,
                }
            )
            for call in tool_calls:
                import json

                try:
                    args = json.loads(call["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args = {}
                result = tools.run_tool(call["function"]["name"], args)
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

    return None
