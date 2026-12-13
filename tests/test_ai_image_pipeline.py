"""End-to-end tests for AI image generation and delivery.

Covers the project's required scenarios:
 1. Cloudflare credentials missing
 2. Invalid Cloudflare credentials
 3. Cloudflare API timeout
 4. Cloudflare API error response
 5. Invalid or empty image response
 6. Valid PNG response
 7. Telegram image upload success
 8. Telegram image upload failure
 9. English text query -> text + one AI image
10. Tamil text query -> Tamil text + one AI image
11. English voice query -> text + voice + one AI image
12. Tamil voice query -> Tamil text + voice + one AI image
"""
import asyncio
import base64
import io
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from PIL import Image

import ai_visual
import config
import handlers


def _png_bytes(color=(10, 20, 30)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, format="PNG")
    return buf.getvalue()


def _cf_response(status_code=200, json_data=None, content=b"", content_type="application/json"):
    """A minimal stand-in for httpx.Response, good enough for ai_visual.py."""
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status_code
    resp.headers = {"content-type": content_type}
    resp.content = content
    resp.text = (str(json_data) if json_data is not None else repr(content))[:500]
    if json_data is not None:
        resp.json.return_value = json_data
    return resp


async def _drain_visual_tasks():
    """Let any background '_send_ai_visual' task spawned by a handler finish."""
    for _ in range(3):
        await asyncio.sleep(0)
    tasks = [t for t in handlers._VISUAL_TASKS if not t.done()]
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)


def _fake_message(**extra) -> SimpleNamespace:
    return SimpleNamespace(
        reply_text=AsyncMock(),
        reply_voice=AsyncMock(),
        reply_photo=AsyncMock(),
        **extra,
    )


def _fake_text_update(chat_id: int, text: str) -> SimpleNamespace:
    message = _fake_message(text=text, chat_id=chat_id)
    chat = SimpleNamespace(id=chat_id, type="private")
    user = SimpleNamespace(id=chat_id, username="owner", first_name="Owner")
    return SimpleNamespace(
        effective_chat=chat, effective_user=user, effective_message=message,
        message=message, callback_query=None,
    )


def _fake_voice_update(chat_id: int) -> SimpleNamespace:
    media = SimpleNamespace(get_file=AsyncMock(return_value=SimpleNamespace(
        download_to_drive=AsyncMock(),
    )))
    message = _fake_message(voice=media, audio=None, chat_id=chat_id, message_id=1)
    chat = SimpleNamespace(id=chat_id, type="private")
    user = SimpleNamespace(id=chat_id, username="owner", first_name="Owner")
    return SimpleNamespace(
        effective_chat=chat, effective_user=user, effective_message=message,
        message=message, callback_query=None,
    )


class _OwnerMixin:
    def setUp(self):
        self._orig_owner = config.OWNER_CHAT_ID
        config.OWNER_CHAT_ID = "999"
        handlers.PENDING.clear()
        handlers.HISTORY.clear()
        handlers.LAST_LANG.clear()
        handlers.VISUAL_PROMPTS.clear()
        handlers._VISUAL_TASKS.clear()

    def tearDown(self):
        config.OWNER_CHAT_ID = self._orig_owner


# ---------------------------------------------------------------------------
# 1-2: Cloudflare credentials
# ---------------------------------------------------------------------------
class CloudflareCredentialTests(unittest.IsolatedAsyncioTestCase):
    async def test_1_missing_credentials_returns_none_without_network_call(self):
        with patch.object(ai_visual.config, "CLOUDFLARE_ACCOUNT_ID", ""), \
             patch.object(ai_visual.config, "CLOUDFLARE_API_TOKEN", ""), \
             patch("httpx.AsyncClient.post", new=AsyncMock()) as mock_post:
            result = await ai_visual.generate("11 beds are vacant")
        self.assertIsNone(result)
        mock_post.assert_not_awaited()

    async def test_2_invalid_credentials_401_fails_fast_without_retrying(self):
        resp = _cf_response(
            status_code=401,
            json_data={"success": False, "errors": [{"code": 10000, "message": "Unauthorized"}]},
        )
        with patch.object(ai_visual.config, "CLOUDFLARE_ACCOUNT_ID", "acct"), \
             patch.object(ai_visual.config, "CLOUDFLARE_API_TOKEN", "bad-token"), \
             patch("httpx.AsyncClient.post", new=AsyncMock(return_value=resp)) as mock_post:
            result = await ai_visual.generate("11 beds are vacant")
        self.assertIsNone(result)
        self.assertEqual(mock_post.await_count, 1, "a permanent auth failure must not be retried")


# ---------------------------------------------------------------------------
# 3-4: transient Cloudflare failures (timeout, 5xx) ARE retried, then give up
# ---------------------------------------------------------------------------
class CloudflareTransientFailureTests(unittest.IsolatedAsyncioTestCase):
    async def test_3_timeout_is_retried_up_to_the_limit_then_returns_none(self):
        with patch.object(ai_visual.config, "CLOUDFLARE_ACCOUNT_ID", "acct"), \
             patch.object(ai_visual.config, "CLOUDFLARE_API_TOKEN", "token"), \
             patch.object(ai_visual, "RETRY_BACKOFF_SECONDS", 0), \
             patch("httpx.AsyncClient.post", new=AsyncMock(side_effect=httpx.ReadTimeout("timed out"))) as mock_post:
            result = await ai_visual.generate("Rent is pending for 2 tenants")
        self.assertIsNone(result)
        self.assertEqual(mock_post.await_count, ai_visual.MAX_ATTEMPTS)

    async def test_4_server_error_response_is_retried_then_returns_none(self):
        resp = _cf_response(status_code=503, json_data={"success": False, "errors": [{"message": "overloaded"}]})
        with patch.object(ai_visual.config, "CLOUDFLARE_ACCOUNT_ID", "acct"), \
             patch.object(ai_visual.config, "CLOUDFLARE_API_TOKEN", "token"), \
             patch.object(ai_visual, "RETRY_BACKOFF_SECONDS", 0), \
             patch("httpx.AsyncClient.post", new=AsyncMock(return_value=resp)) as mock_post:
            result = await ai_visual.generate("Rent is pending for 2 tenants")
        self.assertIsNone(result)
        self.assertEqual(mock_post.await_count, ai_visual.MAX_ATTEMPTS)


# ---------------------------------------------------------------------------
# 5-6: response content validation
# ---------------------------------------------------------------------------
class CloudflareResponseContentTests(unittest.IsolatedAsyncioTestCase):
    async def test_5a_empty_image_field_returns_none(self):
        resp = _cf_response(status_code=200, json_data={"success": True, "result": {"image": ""}})
        with patch.object(ai_visual.config, "CLOUDFLARE_ACCOUNT_ID", "acct"), \
             patch.object(ai_visual.config, "CLOUDFLARE_API_TOKEN", "token"), \
             patch("httpx.AsyncClient.post", new=AsyncMock(return_value=resp)):
            result = await ai_visual.generate("3 tenants are moving out")
        self.assertIsNone(result)

    async def test_5b_non_image_bytes_are_rejected_even_with_image_content_type(self):
        resp = _cf_response(status_code=200, content=b"not actually an image", content_type="image/png")
        with patch.object(ai_visual.config, "CLOUDFLARE_ACCOUNT_ID", "acct"), \
             patch.object(ai_visual.config, "CLOUDFLARE_API_TOKEN", "token"), \
             patch("httpx.AsyncClient.post", new=AsyncMock(return_value=resp)):
            result = await ai_visual.generate("3 tenants are moving out")
        self.assertIsNone(result)

    async def test_6_valid_png_response_is_decoded_and_returned(self):
        png = _png_bytes()
        b64 = base64.b64encode(png).decode()
        resp = _cf_response(status_code=200, json_data={"success": True, "result": {"image": b64}})
        with patch.object(ai_visual.config, "CLOUDFLARE_ACCOUNT_ID", "acct"), \
             patch.object(ai_visual.config, "CLOUDFLARE_API_TOKEN", "token"), \
             patch("httpx.AsyncClient.post", new=AsyncMock(return_value=resp)) as mock_post:
            result = await ai_visual.generate("11 beds are vacant")
        self.assertEqual(result, png)
        self.assertEqual(ai_visual.suggested_filename(result), "visual.png")
        self.assertEqual(mock_post.await_count, 1, "a valid response must not be retried")


# ---------------------------------------------------------------------------
# 7-8: Telegram delivery
# ---------------------------------------------------------------------------
class TelegramDeliveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_7_telegram_upload_success_sends_exactly_one_photo_with_filename(self):
        png = _png_bytes()
        message = _fake_message()
        with patch.object(handlers.ai_visual, "generate", new=AsyncMock(return_value=png)):
            await handlers._send_ai_visual(message, "11 beds are vacant", "How many beds are vacant?")
        message.reply_photo.assert_awaited_once()
        _, kwargs = message.reply_photo.await_args
        self.assertEqual(kwargs["photo"], png)
        self.assertEqual(kwargs["filename"], "visual.png")

    async def test_8_telegram_upload_failure_is_caught_and_never_raises(self):
        png = _png_bytes()
        message = _fake_message()
        message.reply_photo = AsyncMock(side_effect=RuntimeError("Telegram said no"))
        with patch.object(handlers.ai_visual, "generate", new=AsyncMock(return_value=png)):
            await handlers._send_ai_visual(message, "11 beds are vacant", "How many beds are vacant?")  # must not raise
        message.reply_photo.assert_awaited_once()

    async def test_no_photo_is_sent_when_generation_fails(self):
        message = _fake_message()
        with patch.object(handlers.ai_visual, "generate", new=AsyncMock(return_value=None)):
            await handlers._send_ai_visual(message, "11 beds are vacant", "How many beds are vacant?")
        message.reply_photo.assert_not_awaited()


# ---------------------------------------------------------------------------
# 9-12: full text/voice flows produce text (+voice) + exactly one AI image
# ---------------------------------------------------------------------------
class FullQueryFlowTests(_OwnerMixin, unittest.IsolatedAsyncioTestCase):
    async def test_9_english_text_query_sends_text_and_one_image(self):
        png = _png_bytes()
        update = _fake_text_update(999, "How many beds are vacant?")
        with patch.object(handlers.llm, "ask", new=AsyncMock(return_value="11 beds are vacant 🛏️")), \
             patch.object(handlers.ai_visual, "generate", new=AsyncMock(return_value=png)):
            await handlers.on_text(update, SimpleNamespace())
            await _drain_visual_tasks()

        update.message.reply_text.assert_awaited_once()
        self.assertIn("11 beds", update.message.reply_text.await_args.args[0])
        update.message.reply_photo.assert_awaited_once()
        self.assertEqual(update.message.reply_photo.await_args.kwargs["photo"], png)

    async def test_10_tamil_text_query_sends_tamil_text_and_one_image(self):
        png = _png_bytes()
        tamil_question = "எத்தனை படுக்கைகள் காலியாக உள்ளன?"
        tamil_answer = "11 படுக்கைகள் காலியாக உள்ளன."
        update = _fake_text_update(999, tamil_question)
        with patch.object(handlers.llm, "ask", new=AsyncMock(return_value=tamil_answer)), \
             patch.object(handlers.ai_visual, "generate", new=AsyncMock(return_value=png)) as mock_gen:
            await handlers.on_text(update, SimpleNamespace())
            await _drain_visual_tasks()

        update.message.reply_text.assert_awaited_once_with(tamil_answer, reply_markup=None)
        update.message.reply_photo.assert_awaited_once()
        # The image prompt is built from the (Tamil) answer actually sent.
        mock_gen.assert_awaited_once_with(tamil_answer, tamil_question)

    async def test_11_english_voice_query_sends_text_voice_and_one_image(self):
        png = _png_bytes()
        update = _fake_voice_update(999)
        with patch.object(handlers.voice, "transcribe", return_value=("How many beds are vacant?", "en")), \
             patch.object(handlers.voice, "speak", return_value="/tmp/does-not-matter.mp3"), \
             patch("builtins.open", MagicMock()), \
             patch("os.remove"), \
             patch.object(handlers.llm, "ask", new=AsyncMock(return_value="11 beds are vacant.")), \
             patch.object(handlers.ai_visual, "generate", new=AsyncMock(return_value=png)):
            await handlers.on_voice(update, SimpleNamespace())
            await _drain_visual_tasks()

        update.message.reply_voice.assert_awaited_once()
        update.message.reply_text.assert_awaited_once()
        update.message.reply_photo.assert_awaited_once()
        self.assertEqual(update.message.reply_photo.await_args.kwargs["photo"], png)

    async def test_12_tamil_voice_query_sends_text_voice_and_one_image(self):
        png = _png_bytes()
        tamil_answer = "11 படுக்கைகள் காலியாக உள்ளன."
        update = _fake_voice_update(999)
        with patch.object(handlers.voice, "transcribe", return_value=("எத்தனை படுக்கைகள் காலியாக உள்ளன?", "ta")), \
             patch.object(handlers.voice, "speak", return_value="/tmp/does-not-matter.mp3"), \
             patch("builtins.open", MagicMock()), \
             patch("os.remove"), \
             patch.object(handlers.llm, "ask", new=AsyncMock(return_value=tamil_answer)), \
             patch.object(handlers.ai_visual, "generate", new=AsyncMock(return_value=png)):
            await handlers.on_voice(update, SimpleNamespace())
            await _drain_visual_tasks()

        update.message.reply_voice.assert_awaited_once()
        update.message.reply_text.assert_awaited_once_with(tamil_answer)
        update.message.reply_photo.assert_awaited_once()
        self.assertEqual(update.message.reply_photo.await_args.kwargs["photo"], png)

    async def test_image_generation_never_blocks_the_text_or_voice_reply(self):
        """A Cloudflare call that hangs must not delay the text reply already sent."""
        hang = asyncio.Event()

        async def _slow_generate(*_args, **_kwargs):
            await hang.wait()
            return _png_bytes()

        update = _fake_text_update(999, "How many beds are vacant?")
        # The patch must stay active for as long as the background task might
        # still run: a fire-and-forget task scheduled inside on_text() is not
        # guaranteed to reach its first `await` before on_text() itself returns.
        with patch.object(handlers.llm, "ask", new=AsyncMock(return_value="11 beds are vacant.")), \
             patch.object(handlers.ai_visual, "generate", new=_slow_generate):
            await asyncio.wait_for(handlers.on_text(update, SimpleNamespace()), timeout=1)
            update.message.reply_text.assert_awaited_once()
            update.message.reply_photo.assert_not_awaited()  # still generating in the background
            hang.set()
            await _drain_visual_tasks()
            update.message.reply_photo.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
