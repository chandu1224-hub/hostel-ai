"""Telegram handlers: commands, free text and voice notes."""
import asyncio
import html
import json
import os
import re
import secrets
import tempfile
import time
from datetime import datetime

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

import config
import db
import i18n
import llm
import nlp
import report
import sheet
import tools
import vision
import voice
import ai_visual

HISTORY: dict[int, list[dict]] = {}
MAX_HISTORY = 12
LAST_LANG: dict[int, str] = {}
VISUAL_PROMPTS: dict[str, tuple[str, str]] = {}

# Data-changing actions waiting for a yes/no confirmation.
PENDING: dict[int, dict] = {}
PENDING_TTL = 600  # seconds

YES_WORDS = {
    "yes", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm", "confirmed",
    "correct", "proceed",
}
NO_WORDS = {"no", "nope", "cancel", "stop", "never"}


def _is_yes(text: str) -> bool:
    low = f" {text.lower().strip()} "
    if set(re.findall(r"[a-z]+", low)) & YES_WORDS:
        return True
    return any(
        word in low
        for word in ["do it", "go ahead", "சரி", "ஆம்", "ஆமாம்", "செய்", "போடு"]
    )


def _is_no(text: str) -> bool:
    low = f" {text.lower().strip()} "
    if set(re.findall(r"[a-z]+", low)) & NO_WORDS:
        return True
    return any(
        word in low
        for word in ["don't", "வேண்டாம்", "இல்லை"]
    )

WELCOME = (
    "👋 Welcome to *PG Manager AI*!\n\n"
    "I track your beds, tenants, rent and vacating dates — by text or voice, "
    "in English or தமிழ்.\n\n"
    "*Try asking:*\n"
    "• How many beds are vacant?\n"
    "• எத்தனை படுக்கைகள் காலி?\n"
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
    "/delete – remove one or more tenants\n"
    "/clearvacated – clear old records\n"
    "/backup – download all data as JSON\n\n"
    "🎤 Just send a voice note — I’ll answer in the same language.\n"
    "📸 Send a photo of your register page — I’ll read it and update the sheet.\n"
    "📄 Drag and drop an Excel (.xlsx) or CSV tenant list — I’ll add them all."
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
        return False
    chat = update.effective_chat
    if not chat or str(chat.id) != str(config.OWNER_CHAT_ID):
        return False
    user = update.effective_user
    if user and getattr(chat, "type", "private") == "private" and str(user.id) != str(config.OWNER_CHAT_ID):
        return False
    return True


async def _deny(update: Update) -> None:
    if update.callback_query:
        await update.callback_query.answer("🔒 This bot is private.", show_alert=True)
    elif update.effective_message:
        await update.effective_message.reply_text("🔒 This bot is private.")


def _confirm_markup(token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Yes", callback_data=f"confirm:{token}"),
            InlineKeyboardButton("❌ No", callback_data=f"cancel:{token}"),
        ]
    ])


async def _ask_confirm(
    update: Update, actions: list[dict], prompt: str, lang: str = "en", count: int | None = None
) -> None:
    chat_id = update.effective_chat.id
    token = secrets.token_hex(4)
    PENDING[chat_id] = {
        "actions": actions,
        "lang": lang,
        "ts": time.time(),
        "token": token,
        "count": count,
    }
    await update.effective_message.reply_text(
        prompt, parse_mode="Markdown", reply_markup=_confirm_markup(token)
    )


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

    try:
        rent_val = float(parts[4]) if parts[4] else None
    except ValueError:
        return await update.message.reply_text("Rent amount must be a number.")

    data = {
        "name": parts[0],
        "phone": parts[1] or None,
        "workplace": parts[2] or None,
        "bed": parts[3] or None,
        "rent_amount": rent_val,
        "advance_status": parts[5].lower() or None,
        "join_date": parts[6] or None,
    }
    if not data["name"]:
        return await update.message.reply_text(ADD_USAGE, parse_mode="Markdown")

    action = {"name": "add_tenant", "args": data}
    await _ask_confirm(
        update,
        [action],
        f"Confirm add: *{tools.describe_action(action)}*?",
        LAST_LANG.get(update.effective_chat.id, "en"),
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
    tenant = db.find_tenant(name, active_only=True)
    if not tenant:
        return await update.message.reply_text(f"⚠️ No active tenant found matching '{name}'")
    final_amount = amount if amount is not None else float(tenant["rent_amount"] or 0)
    action = {"name": "record_payment", "args": {"tenant_name": tenant["name"], "amount": final_amount}}
    await _ask_confirm(
        update,
        [action],
        f"Confirm payment: *{tenant['name']}* — ₹{int(final_amount):,}?",
        LAST_LANG.get(update.effective_chat.id, "en"),
    )


async def cmd_vacate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    if not context.args:
        return await update.message.reply_text("Usage: `/vacate Ravi` or `/vacate Ravi 2026-12-31`", parse_mode="Markdown")
    name = context.args[0]
    when = context.args[1] if len(context.args) > 1 else None
    tenant = db.find_tenant(name, active_only=True)
    if not tenant:
        return await update.message.reply_text(f"⚠️ No active tenant found matching '{name}'")
    action = {"name": "vacate_tenant", "args": {"tenant_name": tenant["name"], "date": when}}
    await _ask_confirm(
        update,
        [action],
        f"Confirm vacate: *{tenant['name']}*" + (f" on {when}" if when else "") + "?",
        LAST_LANG.get(update.effective_chat.id, "en"),
    )


async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Archive one or more tenants (keeps payment history): /delete Ravi, Kumar."""
    if not _auth(update):
        return await _deny(update)
    raw = " ".join(context.args).strip()
    if not raw:
        return await update.message.reply_text(
            "Usage: `/delete Ravi` or `/delete Ravi, Kumar, Priya`\n"
            "To archive tenants who already left: `/clearvacated`",
            parse_mode="Markdown",
        )

    names = [part.strip() for part in re.split(r"[,;]|\band\b", raw) if part.strip()]
    if len(names) == 1:
        action = {"name": "delete_tenant", "args": {"tenant_name": names[0]}}
    else:
        action = {"name": "delete_tenants", "args": {"tenant_names": names}}
    await _ask_confirm(
        update,
        [action],
        f"Confirm archive (payment history kept): *{tools.describe_action(action)}*?",
        LAST_LANG.get(update.effective_chat.id, "en"),
    )


async def cmd_clearvacated(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Archive every tenant who has already vacated (keeps payment history)."""
    if not _auth(update):
        return await _deny(update)
    vacated = [t for t in db.list_tenants(include_vacated=True) if t["status"] == "vacated"]
    if not vacated:
        return await update.message.reply_text("Nothing to clear — no vacated tenants.")
    action = {"name": "delete_vacated", "args": {}}
    await _ask_confirm(
        update,
        [action],
        f"Confirm archive *{len(vacated)}* vacated tenant(s) (payment history kept)?",
        LAST_LANG.get(update.effective_chat.id, "en"),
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

    # Trust the words over Whisper's language label: an English sentence is
    # often mislabelled as Tamil/Hindi, which used to force a reply in the
    # wrong language. The text itself is the source of truth.
    detected = nlp.detect_lang(text)
    if re.search(r"[^\W\d_]", text, re.UNICODE):
        lang = detected
    else:
        lang = lang_hint or detected
    LAST_LANG[chat_id] = lang

    tools.clear_pending()
    reply = await llm.ask(history, text, lang)
    pending = tools.take_pending()
    if pending:
        PENDING[chat_id] = {
            "action": pending,
            "lang": lang,
            "ts": time.time(),
            "token": secrets.token_hex(4),
        }
        if not reply:
            reply = f"Confirm: {tools.describe_action(pending)}?"

    if not reply:
        reply, lang = nlp.answer(text)

    # For supported PG data intents, use the local bilingual templates if the
    # model unexpectedly answers in a different language than the owner used.
    reply_lang = nlp.detect_lang(reply)
    intent = nlp.detect_intent(text)
    if lang in ("ta", "hi") and reply_lang != lang and intent in (
        "stats", "vacant_list", "occupied_list", "tenants", "rent", "vacating"
    ):
        reply, lang = nlp.answer(text)

    HISTORY[chat_id] = (history + [
        {"role": "user", "text": text},
        {"role": "assistant", "text": reply},
    ])[-MAX_HISTORY:]
    return reply, lang


async def _send_answer(
    message, reply: str, lang: str, as_voice: bool, reply_markup=None
) -> None:
    if as_voice:
        try:
            path = await asyncio.to_thread(voice.speak, reply, lang)
            with open(path, "rb") as audio:
                await message.reply_voice(voice=audio, reply_markup=reply_markup)
            os.remove(path)
            # Telegram voice notes are paired with their readable text answer.
            await message.reply_text(reply)
            return
        except Exception as exc:  # noqa: BLE001
            print(f"[tts] failed: {exc}")
    await message.reply_text(reply, reply_markup=reply_markup)


def _apply_pending(item: dict) -> str:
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
        return (
            i18n.t(lang, "done", detail=done[0])
            if done
            else i18n.t(lang, "failed", error=failed[0] if failed else "error")
        )
    names = ", ".join(done[:6]) + ("…" if len(done) > 6 else "")
    reply = (
        i18n.t(lang, "done_many", n=item.get("count") or len(done), names=names)
        if done
        else i18n.t(lang, "failed", error=failed[0])
    )
    if done and failed:
        reply += "\n" + i18n.t(lang, "failed", error=failed[0])
    return reply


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
        reply = _apply_pending(item)
        await _send_answer(update.message, reply, item["lang"], as_voice)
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


async def on_confirm_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle Yes/No inline confirmation buttons."""
    if not _auth(update):
        return await _deny(update)

    query = update.callback_query
    if not query:
        return
    data = query.data or ""
    action, _, token = data.partition(":")
    chat_id = update.effective_chat.id
    item = PENDING.get(chat_id)

    if not item or item.get("token") != token or time.time() - item["ts"] > PENDING_TTL:
        if item and time.time() - item["ts"] > PENDING_TTL:
            PENDING.pop(chat_id, None)
        await query.answer("Expired or already handled.")
        return

    PENDING.pop(chat_id, None)
    if action == "confirm":
        reply = _apply_pending(item)
    else:
        reply = i18n.t(item["lang"], "cancelled")

    await query.answer()
    await update.effective_message.reply_text(reply)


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
    """Turn OCR/sheet entries into add/update actions for the database."""
    actions: list[dict] = []
    for entry in entries[:200]:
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

        token = secrets.token_hex(4)
        PENDING[chat_id] = {
            "actions": actions, "lang": lang, "ts": time.time(), "count": len(entries), "token": token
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
            reply_markup=_confirm_markup(token),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[photo] failed: {exc}")
        await _send_answer(message, i18n.t(lang, "photo_fail"), lang, as_voice)
    finally:
        if os.path.exists(path):
            os.remove(path)


SHEET_SUFFIXES = (".xlsx", ".xls", ".csv")


async def on_sheet(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Read a dropped Excel/CSV file and prepare the tenant import."""
    if not _auth(update):
        return await _deny(update)

    message = update.message
    document = message.document
    if not document:
        return

    chat_id = update.effective_chat.id
    lang = LAST_LANG.get(chat_id, "en")
    as_voice = report.detect_output(message.caption or "") != "text"
    raw_name = document.file_name or ""
    ext = os.path.splitext(raw_name)[1].lower()

    if ext not in SHEET_SUFFIXES:
        return await _send_answer(
            message,
            i18n.t(lang, "sheet_type"),
            lang,
            as_voice,
        )

    path = os.path.join(tempfile.gettempdir(), f"pg_sheet_{chat_id}_{message.message_id}{ext}")
    try:
        telegram_file = await document.get_file()
        await telegram_file.download_to_drive(path)

        try:
            entries = await asyncio.to_thread(sheet.read_sheet, path)
        except ValueError as exc:
            return await _send_answer(
                message, f"⚠️ {exc}", lang, as_voice
            )

        actions = _import_actions(entries)
        if not actions:
            return await _send_answer(
                message, i18n.t(lang, "sheet_empty"), lang, as_voice
            )

        token = secrets.token_hex(4)
        PENDING[chat_id] = {
            "actions": actions, "lang": lang, "ts": time.time(), "count": len(entries), "token": token
        }
        names = ", ".join(
            f"{entry.get('name')} {entry.get('bed') or ''}".strip()
            for entry in entries[:5]
        )
        if len(entries) > 5:
            names += f" +{len(entries) - 5}"
        await _send_answer(
            message,
            i18n.t(lang, "confirm_import_sheet", n=len(entries), names=names),
            lang,
            as_voice,
            reply_markup=_confirm_markup(token),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[sheet] failed: {exc}")
        await _send_answer(message, i18n.t(lang, "sheet_fail"), lang, as_voice)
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
    pending_item = PENDING.get(update.effective_chat.id)
    markup = _confirm_markup(pending_item["token"]) if pending_item and pending_item.get("token") else None
    # Local Pillow response cards are a presentation enhancement; plain text remains the fallback.
    card_path = None
    try:
        import cards
        card_path = cards.render_card(reply)
        with open(card_path, "rb") as photo:
            await update.message.reply_photo(photo=photo, caption=reply, reply_markup=markup)
    except Exception as exc:  # noqa: BLE001 - card failures must not block the bot reply
        print(f"[cards] render/send failed; falling back to text: {exc}")
        await update.message.reply_text(reply, reply_markup=markup)
    finally:
        if card_path and os.path.exists(card_path):
            os.remove(card_path)
    await _send_ai_visual(update.message, reply, text)


async def _send_ai_visual(message, answer: str, user_text: str = "") -> None:
    try:
        image_bytes = await ai_visual.generate(answer, user_text)
        if not image_bytes:
            return
        token = secrets.token_hex(4)
        VISUAL_PROMPTS[token] = (answer[:900], user_text[:900])
        if len(VISUAL_PROMPTS) > 500:
            VISUAL_PROMPTS.pop(next(iter(VISUAL_PROMPTS)))
        markup = InlineKeyboardMarkup([[
            InlineKeyboardButton("🔄 Regenerate", callback_data=f"visual:again:{token}"),
            InlineKeyboardButton("💡 Explore idea", callback_data=f"visual:idea:{token}"),
        ]])
        await message.reply_photo(photo=image_bytes, reply_markup=markup)
    except Exception as exc:
        print(f"[ai-visual] generation/send failed: {exc}")

async def on_visual_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not _auth(update):
        return await _deny(update)
    query = update.callback_query
    if not query:
        return
    _, action, token = (query.data or "").split(":", 2)
    item = VISUAL_PROMPTS.get(token)
    if not item:
        await query.answer("This image interaction has expired.", show_alert=True)
        return
    answer, user_text = item
    await query.answer()
    if action == "idea":
        await query.message.reply_text("This illustration accompanies the previous answer. Ask a follow-up in chat to explore the topic further.")
        return
    await _send_ai_visual(query.message, answer, user_text + " (fresh visual variation)")

async def _send_animated_feedback(message, kind: str) -> None:
    """Send a small original animated GIF as Telegram animation feedback."""
    path = None
    try:
        import cards
        path = await asyncio.to_thread(cards.render_sticker, kind)
        with open(path, "rb") as animation:
            await message.reply_animation(animation=animation)
    except Exception as exc:  # noqa: BLE001 - animation is optional feedback
        print(f"[sticker] send failed ({kind}): {exc}")
    finally:
        if path and os.path.exists(path):
            os.remove(path)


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
            await _send_animated_feedback(message, "error")
            return await message.reply_text(
                "⚠️ I couldn’t understand that audio — please try again, "
                "or type your question."
            )

        if not transcript:
            await _send_animated_feedback(message, "error")
            return await message.reply_text("🎤 I didn’t catch any words — please try again.")

        if await _handle_pending(update, transcript, as_voice=True):
            return

        # "Give it as text / table / PDF" overrides the voice reply.
        fmt = report.detect_output(transcript)
        if fmt:
            await _reply_in_format(message, transcript, lang, fmt)
            return

        reply, lang = await _process(update, transcript, lang)

        # Keep language matched from the actual answer text, not Whisper's label.
        audio_lang = nlp.detect_lang(reply) or lang
        pending_item = PENDING.get(message.chat_id)
        markup = _confirm_markup(pending_item["token"]) if pending_item and pending_item.get("token") else None

        # Bed-related voice questions attach a current dashboard PNG.
        bed_intent = nlp.detect_intent(transcript)
        bed_terms = (
            "bed", "beds", "vacant", "occupancy", "occupied", "room",
            "படுக்க", "காலி", "நிரம்ப", "kitne", "khali", "bistar",
            "बिस्तर", "खाली", "भरे", "कमरा",
        )
        dashboard_requested = bed_intent in (
            "stats", "vacant_list", "occupied_list", "tenants"
        ) or any(term in transcript.lower() for term in bed_terms)
        if dashboard_requested:
            report_path = None
            try:
                import cards
                report_path = await asyncio.to_thread(cards.render_bed_dashboard, audio_lang)
                caption = (
                    "படுக்கை நிலவரம் · தற்போதைய விவரங்கள்"
                    if audio_lang == "ta"
                    else ("बिस्तर स्थिति · वर्तमान विवरण" if audio_lang == "hi"
                          else "Bed occupancy · Current bed-by-bed details")
                )
                with open(report_path, "rb") as image:
                    await message.reply_photo(photo=image, caption=caption)
            except Exception as exc:  # noqa: BLE001 - visual is optional
                print(f"[bed-dashboard] render/send failed: {exc}")
            finally:
                if report_path and os.path.exists(report_path):
                    os.remove(report_path)

        # Text and voice note are both sent for every successful voice query.
        await _send_answer(message, reply, audio_lang, as_voice=True, reply_markup=markup)
        await _send_ai_visual(message, reply, transcript)
    except Exception as exc:  # noqa: BLE001
        print(f"[voice] handler failed: {exc}")
        await _send_animated_feedback(message, "error")
        raise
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
    app.add_handler(CommandHandler("delete", cmd_delete))
    app.add_handler(CommandHandler("clearvacated", cmd_clearvacated))
    app.add_handler(CommandHandler("backup", cmd_backup))

    app.add_handler(CallbackQueryHandler(on_confirm_callback, pattern=r"^(confirm|cancel):"))
    app.add_handler(CallbackQueryHandler(on_visual_callback, pattern=r"^visual:(again|idea):"))
    app.add_handler(
        MessageHandler(filters.PHOTO | filters.Document.IMAGE, on_photo)
    )
    app.add_handler(
        MessageHandler(
            filters.Document.FileExtension("xlsx")
            | filters.Document.FileExtension("xls")
            | filters.Document.FileExtension("csv"),
            on_sheet,
        )
    )
    app.add_handler(
        MessageHandler((filters.VOICE | filters.AUDIO) & ~filters.COMMAND, on_voice)
    )
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, on_text))
    app.add_error_handler(on_error)
