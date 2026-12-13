"""AI-generated companion illustrations for Telegram answers.

Images are grounded strictly in the final answer text supplied by the bot.
"""
import asyncio
import base64
import io
import logging
import re

import httpx
from PIL import Image, UnidentifiedImageError

import config

logger = logging.getLogger(__name__)
MODEL = "@cf/black-forest-labs/flux-1-schnell"

MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 2.0
RETRYABLE_STATUS_CODES = {408, 409, 425, 429, 500, 502, 503, 504}
REQUEST_TIMEOUT = httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=10.0)


class ImageGenerationError(Exception):
    """Raised when Cloudflare could not produce a usable image."""

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def _safe_prompt(answer: str, user_text: str = "") -> str:
    """Create a faithful visual brief from the assistant's final answer only."""
    # The assistant's final answer is the source of truth for image contents.
    # The user query is intentionally not used as visual facts/context.
    source = (answer or "").strip()
    if not source:
        source = "No answer content was supplied. Create no specific factual depiction."
    source = re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", "[private email]", source)
    source = re.sub(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)(?!\d)", "[private phone]", source)
    source = re.sub(r"\s+", " ", source)[:1200]
    return (
        "Create a single clear infographic-style illustration that faithfully visualizes "
        "ONLY the facts and details stated in the following assistant answer. "
        "The assistant answer is the sole source of truth; do not use the user's question "
        "to add or infer facts. Preserve every relevant quantity, count, status, comparison, "
        "and relationship exactly as stated. If the answer says 12 total beds, 11 vacant, "
        "and 1 occupied, the visual must show exactly 12 beds split into 11 vacant and "
        "1 occupied—never different counts. Do not add tenants, beds, rent values, dates, "
        "statuses, objects, or claims that are not in the answer. Do not omit important "
        "answer details. Use visual icons, proportions, groups, and layout to communicate "
        "the information; avoid text, letters, labels, watermarks, logos, and identifiable "
        "people because generated text can be inaccurate. Clean modern PG-management "
        "infographic, crisp professional composition, restrained blue/green palette, "
        "light background, 16:9 landscape. Answer to visualize verbatim (sanitized only "
        "for private contact information): " + source
    )


def _extract_image_bytes(response: httpx.Response) -> bytes:
    content_type = response.headers.get("content-type", "").lower()
    if "json" in content_type:
        try:
            payload = response.json()
        except ValueError as exc:
            raise ImageGenerationError(
                f"Cloudflare returned unparseable JSON: {response.text[:300]!r}"
            ) from exc
        if payload.get("success") is False:
            errors = payload.get("errors") or []
            raise ImageGenerationError(f"Cloudflare reported failure: {errors[:3]}")
        result = payload.get("result") or {}
        image_data = result.get("image") or result.get("output")
        if isinstance(image_data, list):
            image_data = "".join(image_data)
        if not image_data:
            raise ImageGenerationError(
                f"Cloudflare returned JSON without image data: {str(payload)[:500]}"
            )
        try:
            return base64.b64decode(image_data)
        except (ValueError, TypeError) as exc:
            raise ImageGenerationError("Cloudflare image data was not valid base64") from exc
    return response.content


def _validate_image(image_bytes: bytes) -> None:
    if not image_bytes:
        raise ImageGenerationError("Cloudflare returned an empty image")
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise ImageGenerationError(
            f"Cloudflare response was not a decodable image ({len(image_bytes)} bytes)"
        ) from exc


def suggested_filename(image_bytes: bytes) -> str:
    if image_bytes.startswith(b"\x89PNG"):
        return "visual.png"
    if image_bytes.startswith(b"\xff\xd8"):
        return "visual.jpg"
    return "visual.img"


async def _request_once(client: httpx.AsyncClient, url: str, prompt: str) -> bytes:
    try:
        response = await client.post(
            url,
            headers={"Authorization": "Bearer " + config.CLOUDFLARE_API_TOKEN},
            json={"prompt": prompt},
        )
    except httpx.TimeoutException as exc:
        raise ImageGenerationError(f"Cloudflare image request timed out: {exc}", retryable=True) from exc
    except httpx.HTTPError as exc:
        raise ImageGenerationError(f"Cloudflare image request failed: {exc}", retryable=True) from exc
    if response.status_code >= 400:
        raise ImageGenerationError(
            f"Cloudflare image API returned HTTP {response.status_code}: {response.text[:500]}",
            retryable=response.status_code in RETRYABLE_STATUS_CODES,
        )
    image_bytes = _extract_image_bytes(response)
    _validate_image(image_bytes)
    return image_bytes


async def generate(answer: str, user_text: str = "") -> bytes | None:
    """Generate one image grounded in the final assistant answer; never raises."""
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
    prompt = _safe_prompt(answer, user_text)
    last_error: ImageGenerationError | None = None
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                image_bytes = await _request_once(client, url, prompt)
            except ImageGenerationError as exc:
                last_error = exc
                if not exc.retryable or attempt == MAX_ATTEMPTS:
                    break
                logger.warning(
                    "Cloudflare image attempt %s/%s failed (retrying): %s",
                    attempt, MAX_ATTEMPTS, exc,
                )
                await asyncio.sleep(RETRY_BACKOFF_SECONDS * attempt)
            else:
                logger.info("Cloudflare image generated on attempt %s/%s", attempt, MAX_ATTEMPTS)
                return image_bytes
    logger.error("AI image generation failed after %s attempt(s): %s", MAX_ATTEMPTS, last_error)
    return None
