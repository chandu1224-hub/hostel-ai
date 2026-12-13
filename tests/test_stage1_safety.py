"""Focused Stage 1 safety tests using dummy data and an isolated temp SQLite DB."""
import asyncio
import os
import sqlite3
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import bot
import config
import db
import handlers
import seed
import tools


class _TempDbMixin:
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self._orig_db_path = db.DB_PATH
        self._orig_db_url = db.DB_URL
        self._orig_owner = config.OWNER_CHAT_ID
        self._orig_seed = config.SEED_DEMO

        db.DB_URL = ""
        db.DB_PATH = os.path.join(self._tmpdir.name, "test_hostel.db")
        db.init_db()

        handlers.PENDING.clear()
        handlers.HISTORY.clear()
        handlers.LAST_LANG.clear()
        tools.clear_pending()

    def tearDown(self) -> None:
        db.DB_PATH = self._orig_db_path
        db.DB_URL = self._orig_db_url
        config.OWNER_CHAT_ID = self._orig_owner
        config.SEED_DEMO = self._orig_seed
        self._tmpdir.cleanup()


def _fake_update(chat_id: int, user_id: int | None = None, text: str = "", callback_data: str | None = None):
    msg = SimpleNamespace(
        chat_id=chat_id,
        text=text,
        reply_text=AsyncMock(),
        reply_audio=AsyncMock(),
    )
    chat = SimpleNamespace(id=chat_id, type="private")
    user = SimpleNamespace(id=user_id if user_id is not None else chat_id, username="owner", first_name="Owner")
    cb = None
    if callback_data is not None:
        cb = SimpleNamespace(data=callback_data, answer=AsyncMock(), message=msg)
    return SimpleNamespace(
        effective_chat=chat,
        effective_user=user,
        effective_message=msg,
        message=msg,
        callback_query=cb,
    )


class Stage1SafetyTests(_TempDbMixin, unittest.TestCase):
    def test_refuses_startup_without_owner_chat_id(self) -> None:
        config.OWNER_CHAT_ID = ""
        with patch.object(config, "BOT_TOKEN", "dummy-token"), patch("bot.Application") as mock_app:
            bot.main()
            mock_app.builder.assert_not_called()

    def test_auth_blocks_missing_or_wrong_owner_on_handlers_and_buttons(self) -> None:
        config.OWNER_CHAT_ID = ""
        upd_no_owner = _fake_update(1001)
        self.assertFalse(handlers._auth(upd_no_owner))

        config.OWNER_CHAT_ID = "999"
        intruder_msg = _fake_update(1001, text="hello")
        intruder_cb = _fake_update(1001, callback_data="confirm:abcd")

        asyncio.run(handlers.cmd_start(intruder_msg, SimpleNamespace(args=[])))
        asyncio.run(handlers.cmd_add(intruder_msg, SimpleNamespace(args=["Dummy", "|", "999"])))
        asyncio.run(handlers.on_text(intruder_msg, SimpleNamespace()))
        asyncio.run(handlers.on_confirm_callback(intruder_cb, SimpleNamespace()))

        self.assertEqual(intruder_msg.message.reply_text.await_count, 3)
        intruder_cb.callback_query.answer.assert_awaited_once()
        self.assertEqual(db.list_tenants(include_vacated=True), [])

        owner_upd = _fake_update(999)
        self.assertTrue(handlers._auth(owner_upd))

    def test_ai_cannot_bypass_confirmation_and_commands_require_yes(self) -> None:
        config.OWNER_CHAT_ID = "999"
        # AI passing _confirmed=True must still be blocked
        res = tools.run_tool("add_tenant", {"name": "Bypass Attempt", "_confirmed": True})
        self.assertFalse(res["ok"])
        self.assertTrue(res["confirmation_required"])
        self.assertEqual(db.list_tenants(), [])

        # /add queues pending instead of inserting immediately
        ctx = SimpleNamespace(args=["Test", "Tenant", "|", "9000000001", "|", "|", "R1-B1", "|", "5000"])
        upd_add = _fake_update(999)
        asyncio.run(handlers.cmd_add(upd_add, ctx))
        self.assertEqual(db.list_tenants(), [])
        token = handlers.PENDING[999]["token"]

        # Confirm button executes the pending add
        upd_confirm = _fake_update(999, callback_data=f"confirm:{token}")
        asyncio.run(handlers.on_confirm_callback(upd_confirm, SimpleNamespace()))
        tenants = db.list_tenants()
        self.assertEqual(len(tenants), 1)
        self.assertEqual(tenants[0]["name"], "Test Tenant")

        # /paid requires confirmation too
        upd_paid = _fake_update(999)
        asyncio.run(handlers.cmd_paid(upd_paid, SimpleNamespace(args=["Test", "5000"])))
        self.assertEqual(db.payments_for("Test Tenant"), [])
        paid_token = handlers.PENDING[999]["token"]
        asyncio.run(handlers.on_confirm_callback(_fake_update(999, callback_data=f"confirm:{paid_token}"), SimpleNamespace()))
        self.assertEqual(len(db.payments_for("Test Tenant")), 1)

    def test_archive_instead_of_delete_keeps_payment_history(self) -> None:
        tid = db.add_tenant({"name": "Alpha", "bed": "R1-B1", "rent_amount": 5000})
        db.record_payment("Alpha", 5000, "2026-12")
        res = db.delete_tenant("Alpha")
        self.assertTrue(res["archived"])
        self.assertEqual(res["bed_freed"], "R1-B1")

        # Not in active/vacated lists, bed is vacant
        self.assertEqual(db.list_tenants(include_vacated=True), [])
        beds = {b["label"]: b for b in db.list_beds()}
        self.assertEqual(beds["R1-B1"]["status"], "vacant")

        # Row and payment history remain in DB
        dump = db.dump()
        self.assertEqual(len(dump["tenants"]), 1)
        self.assertEqual(dump["tenants"][0]["status"], "archived")
        self.assertEqual(len(dump["payments"]), 1)
        self.assertEqual(dump["payments"][0]["tenant_id"], tid)

        # Vacated tenant archived via delete_vacated also keeps payments
        tid2 = db.add_tenant({"name": "Beta", "bed": "R1-B1", "rent_amount": 5000})
        db.record_payment("Beta", 5000, "2026-12")
        db.vacate_tenant("Beta")
        cleared = db.delete_vacated()
        self.assertEqual(cleared["deleted"], ["Beta"])
        self.assertEqual(len(db.dump()["payments"]), 2)
        self.assertEqual(db.tenant_by_id(tid2)["status"], "archived")

    def test_one_active_tenant_per_bed(self) -> None:
        db.add_tenant({"name": "First", "bed": "R2-B1", "rent_amount": 5000})
        with self.assertRaises(ValueError):
            db.add_tenant({"name": "Second", "bed": "R2-B1", "rent_amount": 5000})

        t2 = db.add_tenant({"name": "Mover", "bed": "R2-B2", "rent_amount": 5000})
        with self.assertRaises(ValueError):
            db.assign_bed("Mover", "R2-B1")
        # Mover still keeps R2-B2 on failed move
        self.assertEqual(db.tenant_by_id(t2)["bed"], "R2-B2")

        # DB-level unique partial index prevents duplicate active bed assignment directly
        with db.connection() as conn:
            bed_id = conn.execute("SELECT id FROM beds WHERE label='R2-B1'").fetchone()["id"]
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO tenants (name, bed_id, status) VALUES ('Direct', ?, 'active')", (bed_id,))

        # Once vacated, bed can be reused
        db.vacate_tenant("First")
        db.assign_bed("Mover", "R2-B1")
        self.assertEqual(db.tenant_by_id(t2)["bed"], "R2-B1")

    def test_seed_demo_gate(self) -> None:
        config.SEED_DEMO = False
        seed.main()
        self.assertEqual(db.stats()["beds_total"], 0)

        config.SEED_DEMO = True
        seed.main()
        self.assertGreater(db.stats()["beds_total"], 0)


if __name__ == "__main__":
    unittest.main()
