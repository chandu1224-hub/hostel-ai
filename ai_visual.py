"""AI-generated companion illustrations for Telegram answers."""
import base64
import logging
import re

import httpx

import config

logger = logging.getLogger(__name__)
MODEL = "@cf/black-forest-labs/flux-1-schnell"


def _safe_prompt(answer: str, user_text: str = "") -> str:
    """Build a concise visual brief, keeping personal data out of image prompts."""
    source = (answer or user_text or "A helpful assistant response").strip()
    source = re.sub(r"(?i)\\b[\\w.+-]+@[\\w.-]+\\.[a-z]{2,}\\b", "[private email]", source)
    source = re.sub(r"(?<!\\d)(?:\\+?\\d[\\d\\s().-]{7,}\\d)(?!\\d)", "[private phone]", source)
    source = re.sub(r"₹\\s*[\\d,]+(?:\\.\\d+)?", "a rupee amount", source)
    source = re.sub(r"\\b\\d{4,}\\b", "[number]", source)
    source = re.sub(r"\\s+", " ", source)[:650]
    return (
        "Create one high-quality 16:9 editorial infographic-style illustration for a "
        "hostel/PG owner. Use a clean modern dashboard-inspired visual, clear visual "
        "hierarchy, realistic simple icons, attractive but restrained colors, crisp "
        "details, and a light background. Show the concept visually; do not draw any "
        "text, letters, numbers, labels, watermarks, logos, or identifiable people. "
        "The illustration must directly match this answer: " + source
    )


async def generate(answer: str, user_text: str = "") -> bytes | None:
    missing = [
        name for name, value in (
            ("CLOUDFLARE_ACCOUNT_ID", config.CLOUDFLARE_ACCOUNT_ID),
            ("CLOUDFLARE_API_TOKEN", config.CLOUDFLARE_API_TOKEN),
        ) if not value
    ]
    if missing:
        logger.error("AI image generation disabled; missing Render env vars: %s", ", ".join(missing))
        return None

    url = (
        "https://api.cloudflare.com/client/v4/accounts/"
        + config.CLOUDFLARE_ACCOUNT_ID
        + "/ai/run/"
        + MODEL
    )
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            response = await client.post(
                url,
                headers={"Authorization": "Bearer " + config.CLOUDFLARE_API_TOKEN},
                json={"prompt": _safe_prompt(answer, user_text)},
            )
            response.raise_for_status()
    except httpx.HTTPStatusError as exc:
        logger.exception(
            "Cloudflare image API returned HTTP %s: %s",
            exc.response.status_code,
            exc.response.text[:1000],
        )
        raise
    except httpx.HTTPError:
        logger.exception("Cloudflare image API request failed")
        raise

    content_type = response.headers.get("content-type", "").lower()
    if "json" in content_type:
        payload = response.json()
        result = payload.get("result") or {}
        image_data = result.get("image") or result.get("output")
        if isinstance(image_data, list):
            image_data = "".join(image_data)
        if not image_data:
            raise ValueError(
                "Cloudflare returned JSON without image data: "
                + str(payload)[:500]
            )
        try:
            image_bytes = base64.b64decode(image_data)
        except Exception:
            logger.exception("Could not decode Cloudflare's base64 image response")
            raise
    else:
        image_bytes = response.content

    if not image_bytes:
        raise ValueError("Cloudflare returned an empty image")
    if not image_bytes.startswith(b"\\x89PNG") and not image_bytes.startswith(b"\\xff\\xd8"):
        logger.warning("Cloudflare image response has unexpected content type: %s", content_type)
    return image_bytes
