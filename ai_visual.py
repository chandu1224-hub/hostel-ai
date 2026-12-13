"""Optional AI-generated companion illustrations for Telegram answers."""
import base64
import re
import httpx
import config

MODEL = "@cf/black-forest-labs/flux-1-schnell"

def _safe_prompt(answer: str, user_text: str = "") -> str:
    source = (answer or user_text or "A helpful assistant response").strip()
    source = re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", "[private email]", source)
    source = re.sub(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)(?!\d)", "[private phone]", source)
    # Currency symbols (like ₹) are non-word characters, so a \b boundary
    # immediately before them cannot match when preceded by whitespace.
    source = re.sub(r"₹\s*[\d,]+(?:\.\d+)?", "a rupee amount", source)
    source = re.sub(r"\b\d{4,}\b", "[number]", source)
    source = re.sub(r"\s+", " ", source)[:900]
    return ("Create a polished, friendly editorial illustration communicating the key idea. Modern colorful flat 3D/vector hybrid, clear composition, no words, letters, numbers, logos, or identifiable people. Concept: " + source)

async def generate(answer: str, user_text: str = "") -> bytes | None:
    if not config.CLOUDFLARE_ACCOUNT_ID or not config.CLOUDFLARE_API_TOKEN:
        return None
    url = "https://api.cloudflare.com/client/v4/accounts/" + config.CLOUDFLARE_ACCOUNT_ID + "/ai/run/" + MODEL
    async with httpx.AsyncClient(timeout=90) as client:
        response = await client.post(url, headers={"Authorization": "Bearer " + config.CLOUDFLARE_API_TOKEN}, json={"prompt": _safe_prompt(answer, user_text)})
        response.raise_for_status()
        if "json" in response.headers.get("content-type", ""):
            image_data = (response.json().get("result") or {}).get("image")
            if not image_data:
                raise ValueError("Cloudflare response did not include image data")
            return base64.b64decode(image_data)
        if not response.content:
            raise ValueError("Cloudflare returned an empty image")
        return response.content
