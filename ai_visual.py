"""AI-generated companion illustrations for Telegram answers.

Talks to Cloudflare Workers AI (`@cf/black-forest-labs/flux-1-schnell`).
Design notes:
- Transient failures (timeouts, connection errors, HTTP 429/5xx) are retried
  a limited number of times with a short backoff.
- Permanent failures (missing/invalid credentials, bad request, empty or
  corrupt image data) fail fast with one clear log line and are never
  retried.
- Every failure is logged with enough detail to diagnose it (status code,
  truncated response body) without ever logging the API token itself.
- The returned bytes are verified to be a real, decodable image before the
  caller is allowed to send them to Telegram.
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

# Cloudflare Workers AI free tier allows generous per-minute throughput for
# text-to-image, so a handful of retries for *transient* errors is safe and
# won't make things worse.
MAX_ATTEMPTS = 3
RETRY_BACKOFF_SECONDS = 2.0
RETRYABLE_STATUS_CODES = {408, 409, 425, 429, 500, 502, 503, 504}

# Cloudflare connect issues should fail fast (so we can retry quickly);
# the model itself can take a little while to generate, so read gets more room.
REQUEST_TIMEOUT = httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=10.0)


class ImageGenerationError(Exception):
    """Raised when Cloudflare could not produce a usable image.

    `retryable` distinguishes failures worth retrying (timeouts, 5xx, 429)
    from permanent ones (bad credentials, bad request, corrupt output).
    """

    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


def _safe_prompt(answer: str, user_text: str = "") -> str:
    """Build a concise visual brief, keeping personal data out of image prompts."""
    source = (answer or user_text or "A helpful assistant response").strip()
    source = re.sub(r"(?i)\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b", "[private email]", source)
    source = re.sub(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)(?!\d)", "[private phone]", source)
    source = re.sub(r"₹\s*[\d,]+(?:\.\d+)?", "a rupee amount", source)
    source = re.sub(r"\b\d{4,}\b", "[number]", source)
    source = re.sub(r"\s+", " ", source)[:650]
    return (
        "Create one high-quality 16:9 editorial infographic-style illustration for a "
        "hostel/PG owner. Use a clean modern dashboard-inspired visual, clear visual "
        "hierarchy, realistic simple icons, attractive but restrained colors, crisp "
        "details, and a light background. Show the concept visually; do not draw any "
        "text, letters, numbers, labels, watermarks, logos, or identifiable people. "
        "The illustration must directly match this answer: " + source
    )


def _extract_image_bytes(response: httpx.Response) -> bytes:
    """Pull raw image bytes out of a successful Cloudflare response."""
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
            raise ImageGenerationError(
                f"Cloudflare reported failure: {errors[:3]}"
            )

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

    # Some Workers AI models stream the image back as the raw response body.
    return response.content


def _validate_image(image_bytes: bytes) -> None:
    """Raise if the bytes are empty or do not decode as a real image."""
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
    """Pick a filename/extension Telegram will recognise for these bytes."""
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
        retryable = response.status_code in RETRYABLE_STATUS_CODES
        raise ImageGenerationError(
            f"Cloudflare image API returned HTTP {response.status_code}: {response.text[:500]}",
            retryable=retryable,
        )

    image_bytes = _extract_image_bytes(response)
    _validate_image(image_bytes)
    return image_bytes


async def generate(answer: str, user_text: str = "") -> bytes | None:
    """Generate one companion image for `answer`, or return None if it can't.

    Never raises: every failure (missing credentials, Cloudflare error,
    invalid image data) is logged with the real reason and None is returned,
    so a failed image never takes down the text/voice reply that already
    went out.
    """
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
                continue
            else:
                logger.info("Cloudflare image generated on attempt %s/%s", attempt, MAX_ATTEMPTS)
                return image_bytes

    logger.error("AI image generation failed after %s attempt(s): %s", MAX_ATTEMPTS, last_error)
    return None
