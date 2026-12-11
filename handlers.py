"""Telegram handlers: commands, free text and voice notes."""
import asyncio
import html
import json
import os
import re
import tempfile
import time
from datetime import datetime

from telegram import Update
from telegram.ext import CommandHandler, ContextTypes, MessageHandler, filters

import config
import db
import i18n
import llm
import nlp
import report
import tools
import vision
import voice

HISTORY: dict[int, list[dict]] = {}
MAX_HISTORY = 12
LAST_LANG: dict[int, str] = {}

# Data-changing actions waiting for a yes/no confirmation.
PENDING: dict[int, dict] = {}
PENDING_TTL = 600  # seconds

YES_WORDS = {
    "yes", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm", "confirmed",
    "correct", "haan", "han", "ha", "theek", "thik", "karo", "kardo", "proceed",
}
NO_WORDS = {"no", "nope", "cancel", "stop", "never", "nahi", "mat"}


def _is_yes(text: str) -> bool:
    low = f" {text.lower().strip()} "
    if set(re.findall(r"[a-z]+", low)) & YES_WORDS:
        return True
    return any(
        word in low
        for word in ["do it", "go ahead", "சரி", "ஆம்", "ஆமாம்", "செய்", "போடு", "हाँ", "हां", "ठीक", "कर दो", "जी हाँ"]
    )


def _is_no(text: str) -> bool:
    low = f" {text.lower().strip()} "
    if set(re.findall(r"[a-z]+", low)) & NO_WORDS:
        return True
    return any(
        word in low
        for word in ["don't", "வேண்டாம்", "இல்லை", "नहीं", "मत करो", "रद्द"]
    )

WELCOME = (
    "👋 Welcome to *PG Manager AI*!\n\n"
    "I track your beds, tenants, rent and vacating dates — by text or voice, "
    "in English, தமிழ் or हिंदी.\n\n"
    "*Try asking:*\n"
    "• How many beds are vacant?\n"
    "• எத்தனை படுக்கைகள் காலி?\n"
    "• कितने बेड खाली हैं?\n"
    "• Who hasn’t paid rent?\n"
    "• Who is vacating this month?\n\n"
    "*Quick commands:*\n"
    "/stats – bed + rent summary\n"
    "/beds – all beds\n"
    "/tenants – tenant list\n"
    "/rent – overdue rent\n"
    "/vacating – upcoming vacating dates\n"
    "/add – add a tenant\n"
    "/paid – record a payment\n"
    "/vacate – free a bed\n"
    "/backup – download all data as JSON\n\n"
    "🎤 Just send a voice note — I’ll answer in the same language.\n"
    "📸 Send a photo of your register page — I’ll read it and update the sheet."
)

ADD_USAGE = (
    "*Add a tenant*\n"
    "`/add Name | phone | workplace | bed | rent | advance | join_date`\n\n"
    "Only the name is required, e.g.:\n"
    "`/add Ravi | 9876500000 | Infosys | R1-B1 | 6000 | paid`\n\n"
    "Fields after the name can be left empty by keeping the `|`:\n"
    "`/add Ravi | 9876500000 | | R1-B1 | 6000`\n\n"
    "You can also just type *“Add tenant Ravi, bed R1-B1, rent 6000”*."
)


def _auth(update: Update) -> bool:
    if not config.OWNER_CHAT_ID:
        return True
    return str(update.effective_chat.id) == str(config.OWNER_CHAT_ID)


async def _deny(update: Update) -> None:
    await update.effective_message.reply_text("🔒 This bot is private.")


# --------------------------------------------------------------------------
# command handlers
# --------------------------------------------------------------------------
async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    print(f"[chat] start from chat_id={update.effective_chat.id} "
          f"user=@{update.effective_user.username or update.effective_user.first_name}")
    await update.message.reply_text(WELCOME, parse_mode="Markdown")


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await cmd_start(update, context)


async def cmd_stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    await update.message.reply_text(nlp.answer("how many beds are vacant")[0])


async def cmd_beds(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    beds = db.list_beds("all")
    if not beds:
        return await update.message.reply_text(
            "No beds yet. Add one with `/add Name | phone | | R1-B1 | 6000`.",
            parse_mode="Markdown",
        )
    lines = []
    for bed in beds:
        icon = "🟢" if bed["status"] == "vacant" else "🔴"
        who = f" — {bed['tenant']}" if bed["tenant"] else ""
        lines.append(f"{icon} {bed['label']}{who}")
    free = sum(1 for bed in beds if bed["status"] == "vacant")
    text = f"🛏 *Beds* ({len(beds) - free} occupied · {free} vacant)\n" + "\n".join(lines)
    await update.message.reply_text(text, parse_mode="Markdown")


async def cmd_tenants(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    tenants = db.list_tenants()
    if not tenants:
        return await update.message.reply_text("No active tenants yet.")
    lines = []
    for tenant in tenants:
        due = f" · due {tenant['next_due']}" if tenant.get("next_due") else ""
        lines.append(
            f"• *{tenant['name']}* — {tenant['bed'] or 'no bed'} — "
            f"₹{int(tenant['rent_amount'] or 0):,}{due}"
        )
    await update.message.reply_text(
        f"👥 *Active tenants* ({len(tenants)})\n" + "\n".join(lines),
        parse_mode="Markdown",
    )


async def cmd_rent(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    rows = db.rent_report()
    if not rows:
        return await update.message.reply_text("✅ No overdue rent. Everyone is up to date.")
    lines = [
        f"• *{row['name']}* ({row['bed'] or '—'}) — ₹{int(row['rent'] or 0):,} "
        f"— due {row['due_date']} · {row['days_overdue']}d"
        for row in rows
    ]
    await update.message.reply_text(
        f"💰 *Overdue rent* ({len(rows)})\n" + "\n".join(lines),
        parse_mode="Markdown",
    )


async def cmd_vacating(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    rows = db.vacating_report(60)
    if not rows:
        return await update.message.reply_text("No vacating dates in the next 60 days.")
    lines = [
        f"• *{row['name']}* ({row['bed'] or '—'}) — {row['vacating_date']} "
        f"({row['days_left']}d)"
        for row in rows
    ]
    await update.message.reply_text(
        f"🚪 *Vacating soon* ({len(rows)})\n" + "\n".join(lines),
        parse_mode="Markdown",
    )


async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)

    raw = " ".join(context.args).strip()
    if not raw or "|" not in raw:
        return await update.message.reply_text(ADD_USAGE, parse_mode="Markdown")

    parts = [part.strip() for part in raw.split("|")]
    while len(parts) < 7:
        parts.append("")

    data = {
        "name": parts[0],
        "phone": parts[1] or None,
        "workplace": parts[2] or None,
        "bed": parts[3] or None,
        "rent_amount": float(parts[4]) if parts[4] else None,
        "advance_status": parts[5].lower() or None,
        "join_date": parts[6] or None,
    }
    try:
        tenant_id = db.add_tenant(data)
    except Exception as exc:  # noqa: BLE001
        return await update.message.reply_text(f"⚠️ {exc}")

    tenant = db.tenant_by_id(tenant_id)
    await update.message.reply_text(
        f"✅ Added *{tenant['name']}*"
        + (f" to bed *{tenant['bed']}*" if tenant["bed"] else "")
        + (f" — rent ₹{int(tenant['rent_amount']):,}" if tenant["rent_amount"] else ""),
        parse_mode="Markdown",
    )


async def cmd_paid(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    if not context.args:
        return await update.message.reply_text("Usage: `/paid Ravi` or `/paid Ravi 6000`", parse_mode="Markdown")
    name = context.args[0]
    amount = None
    if len(context.args) > 1:
        try:
            amount = float(context.args[1])
        except ValueError:
            return await update.message.reply_text("Amount must be a number.")
    try:
        result = db.record_payment(name, amount)
    except Exception as exc:  # noqa: BLE001
        return await update.message.reply_text(f"⚠️ {exc}")
    await update.message.reply_text(
        f"✅ Payment recorded for *{result['tenant']}* — ₹{int(result['amount']):,} ({result['month']})",
        parse_mode="Markdown",
    )


async def cmd_vacate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    if not context.args:
        return await update.message.reply_text("Usage: `/vacate Ravi` or `/vacate Ravi 2026-12-31`", parse_mode="Markdown")
    try:
        result = db.vacate_tenant(context.args[0], context.args[1] if len(context.args) > 1 else None)
    except Exception as exc:  # noqa: BLE001
        return await update.message.reply_text(f"⚠️ {exc}")
    await update.message.reply_text(
        f"✅ *{result['tenant']}* has vacated. "
        f"Bed {result['bed_freed'] or '—'} is now vacant.",
        parse_mode="Markdown",
    )


async def cmd_backup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send a JSON copy of every bed, tenant and payment."""
    if not _auth(update):
        return await _deny(update)
    data = await asyncio.to_thread(db.dump)
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    await update.message.reply_document(
        document=payload,
        filename=f"hostel_backup_{stamp}.json",
        caption=(
            f"📦 Backup: {len(data['beds'])} beds, {len(data['tenants'])} tenants, "
            f"{len(data['payments'])} payments"
        ),
    )


# --------------------------------------------------------------------------
# AI pipeline (text or transcribed voice)
# --------------------------------------------------------------------------
async def _process(update: Update, text: str, lang_hint: str | None = None) -> tuple[str, str]:
    chat_id = update.effective_chat.id
    history = HISTORY.get(chat_id, [])
    if not history:
        print(f"[chat] first message from chat_id={chat_id}")

    lang = lang_hint or nlp.detect_lang(text)
    LAST_LANG[chat_id] = lang

    tools.clear_pending()
    reply = await llm.ask(history, text, lang_hint)
    pending = tools.take_pending()
    if pending and reply:
        PENDING[chat_id] = {"action": pending, "lang": lang, "ts": time.time()}

    if not reply:
        reply, lang = nlp.answer(text)

    HISTORY[chat_id] = (history + [
        {"role": "user", "text": text},
        {"role": "assistant", "text": reply},
    ])[-MAX_HISTORY:]
    return reply, lang


async def _send_answer(message, reply: str, lang: str, as_voice: bool) -> None:
    if as_voice:
        try:
            path = await asyncio.to_thread(voice.speak, reply, lang)
            with open(path, "rb") as audio:
                await message.reply_audio(audio, title="PG Manager")
            os.remove(path)
            return
        except Exception as exc:  # noqa: BLE001
            print(f"[tts] failed: {exc}")
    await message.reply_text(reply)


async def _handle_pending(update: Update, text: str, as_voice: bool) -> bool:
    """Apply or drop a pending change when the owner answers yes/no."""
    chat_id = update.effective_chat.id
    item = PENDING.get(chat_id)
    if not item:
        return False
    if time.time() - item["ts"] > PENDING_TTL:
        PENDING.pop(chat_id, None)
        return False

    if _is_yes(text):
        PENDING.pop(chat_id, None)
        actions = item.get("actions") or ([item["action"]] if item.get("action") else [])
        lang = item["lang"]
        done: list[str] = []
        failed: list[str] = []
        for action in actions:
            result = tools.execute_pending(action)
            if result.get("ok"):
                done.append(tools.describe_action(action))
            else:
                failed.append(str(result.get("error", "error")))

        if len(actions) <= 1:
            reply = (
                i18n.t(lang, "done", detail=done[0])
                if done
                else i18n.t(lang, "failed", error=failed[0] if failed else "error")
            )
        else:
            names = ", ".join(done[:6]) + ("…" if len(done) > 6 else "")
            reply = (
                i18n.t(lang, "done_many", n=item.get("count") or len(done), names=names)
                if done
                else i18n.t(lang, "failed", error=failed[0])
            )
            if done and failed:
                reply += "\n" + i18n.t(lang, "failed", error=failed[0])
        await _send_answer(update.message, reply, lang, as_voice)
        return True

    if _is_no(text):
        PENDING.pop(chat_id, None)
        await _send_answer(
            update.message, i18n.t(item["lang"], "cancelled"), item["lang"], as_voice
        )
        return True

    # Any other request supersedes the pending change.
    PENDING.pop(chat_id, None)
    return False


async def _send_report(message, text: str, lang: str, fmt: str) -> None:
    """Send the requested report as a monospace table or a PDF document."""
    intent = nlp.report_intent(text)

    if fmt == "table":
        title, headers, rows = report.build_report(intent, lang)
        if not rows:
            return await message.reply_text(i18n.t(lang, "none"))
        table = report.text_table(headers, rows)
        body = f"{title}\n\n{table}"
        return await message.reply_text(
            f"<pre>{html.escape(body)}</pre>", parse_mode="HTML"
        )

    path = await asyncio.to_thread(report.build_pdf, intent, lang)
    try:
        with open(path, "rb") as document:
            await message.reply_document(
                document,
                filename=report.pdf_filename(intent),
                caption=None,
            )
    finally:
        if os.path.exists(path):
            os.remove(path)


async def _reply_in_format(message, text: str, lang: str, fmt: str) -> None:
    """Handle an explicit 'as text / as table / as PDF' request."""
    if fmt == "text":
        reply = await llm.ask([], text, lang)
        if not reply:
            reply, lang = nlp.answer(text)
        return await message.reply_text(reply)
    return await _send_report(message, text, lang, fmt)


IMPORT_FIELDS = [
    "phone", "emergency_contact", "workplace", "work_location", "location",
    "agreed_days", "rent_amount", "advance_amount", "advance_status",
    "join_date", "vacating_date", "notes",
]


def _import_actions(entries: list[dict]) -> list[dict]:
    """Turn OCR entries into add/update actions for the database."""
    actions: list[dict] = []
    for entry in entries[:25]:
        name = str(entry.get("name") or "").strip()
        if not name:
            continue
        bed = str(entry.get("bed") or "").strip().upper() or None
        existing = db.find_tenant(name, active_only=True)

        if existing:
            for field in IMPORT_FIELDS:
                value = entry.get(field)
                if value in (None, "", 0):
                    continue
                if str(existing.get(field) or "") == str(value):
                    continue
                actions.append({
                    "name": "update_tenant",
                    "args": {"name": existing["name"], "field": field, "value": str(value)},
                })
            if bed and (existing.get("bed") or "") != bed:
                actions.append({
                    "name": "assign_bed",
                    "args": {"tenant_name": existing["name"], "bed_label": bed},
                })
        else:
            args: dict = {"name": name}
            for field in IMPORT_FIELDS + ["bed"]:
                value = entry.get(field)
                if value not in (None, "", 0):
                    args[field] = value
            if bed:
                args["bed"] = bed
            actions.append({"name": "add_tenant", "args": args})
    return actions


async def on_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Read a photo of the owner's register and prepare the DB updates."""
    if not _auth(update):
        return await _deny(update)

    message = update.message
    chat_id = update.effective_chat.id
    lang = LAST_LANG.get(chat_id, "en")
    as_voice = report.detect_output(message.caption or "") != "text"

    if message.photo:
        media = message.photo[-1]
        ext = ".jpg"
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        media = message.document
        ext = os.path.splitext(message.document.file_name or "")[1].lower() or ".jpg"
    else:
        return

    path = os.path.join(
        tempfile.gettempdir(), f"pg_photo_{chat_id}_{message.message_id}{ext}"
    )
    try:
        telegram_file = await media.get_file()
        await telegram_file.download_to_drive(path)

        entries = await asyncio.to_thread(vision.extract_entries, path)
        actions = _import_actions(entries)
        if not actions:
            return await _send_answer(
                message, i18n.t(lang, "photo_empty"), lang, as_voice
            )

        PENDING[chat_id] = {
            "actions": actions, "lang": lang, "ts": time.time(), "count": len(entries)
        }
        names = ", ".join(
            f"{entry.get('name')} {entry.get('bed') or ''}".strip()
            for entry in entries[:5]
        )
        if len(entries) > 5:
            names += f" +{len(entries) - 5}"
        await _send_answer(
            message,
            i18n.t(lang, "confirm_import", n=len(entries), names=names),
            lang,
            as_voice,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[photo] failed: {exc}")
        await _send_answer(message, i18n.t(lang, "photo_fail"), lang, as_voice)
    finally:
        if os.path.exists(path):
            os.remove(path)


async def on_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    text = (update.message.text or "").strip()
    if not text:
        return

    if await _handle_pending(update, text, as_voice=False):
        return

    fmt = report.detect_output(text)
    if fmt in ("table", "pdf"):
        return await _send_report(update.message, text, nlp.detect_lang(text), fmt)

    try:
        reply, _ = await _process(update, text)
    except Exception as exc:  # noqa: BLE001
        return await update.message.reply_text(f"⚠️ Something went wrong: {exc}")
    await update.message.reply_text(reply)


async def on_voice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)

    message = update.message
    media = message.voice or message.audio
    if not media:
        return

    path = os.path.join(
        tempfile.gettempdir(),
        f"pg_voice_{message.chat_id}_{message.message_id}.ogg",
    )
    try:
        telegram_file = await media.get_file()
        await telegram_file.download_to_drive(path)

        try:
            transcript, lang = await asyncio.to_thread(voice.transcribe, path)
        except Exception as exc:  # noqa: BLE001
            print(f"[stt] failed: {exc}")
            return await message.reply_text(
                "⚠️ I couldn’t understand that audio — please try again, "
                "or type your question."
            )

        if not transcript:
            return await message.reply_text("🎤 I didn’t catch any words — please try again.")

        if await _handle_pending(update, transcript, as_voice=True):
            return

        # "Give it as text / table / PDF" overrides the voice reply.
        fmt = report.detect_output(transcript)
        if fmt:
            return await _reply_in_format(message, transcript, lang, fmt)

        reply, lang = await _process(update, transcript, lang)

        # Voice in -> voice out only (no text echo, no transcription).
        audio_lang = nlp.detect_lang(reply) or lang
        await _send_answer(message, reply, audio_lang, as_voice=True)
    finally:
        if os.path.exists(path):
            os.remove(path)


# --------------------------------------------------------------------------
async def on_error(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Keep a single bad update (timeout, network blip) from spamming the log."""
    print(f"[error] {context.error}")


def register(app) -> None:
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("stats", cmd_stats))
    app.add_handler(CommandHandler("beds", cmd_beds))
    app.add_handler(CommandHandler("tenants", cmd_tenants))
    app.add_handler(CommandHandler("rent", cmd_rent))
    app.add_handler(CommandHandler("vacating", cmd_vacating))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("paid", cmd_paid))
    app.add_handler(CommandHandler("vacate", cmd_vacate))
    app.add_handler(CommandHandler("backup", cmd_backup))

    app.add_handler(
        MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_photo)
    )
    app.add_handler(
        MessageHandler((filters.VOICE | filters.AUDIO) & ~filters.COMMAND, on_voice)
    )
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
