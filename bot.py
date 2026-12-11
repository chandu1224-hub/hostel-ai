"""Entry point: start the Telegram bot."""
import logging
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from telegram.ext import Application

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import config
import db
import handlers

logging.basicConfig(
    format="%(asctime)s · %(levelname)s · %(name)s · %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)


class _Health(BaseHTTPRequestHandler):
    """Small 200 OK endpoint so cloud hosts know the bot is alive."""

    def do_GET(self):  # noqa: N802
        body = b"PG Manager AI is running\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):  # noqa: N802
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()

    def log_message(self, *args):  # keep the log quiet
        pass


def _start_health_server() -> None:
    try:
        port = int(config.PORT)
        server = ThreadingHTTPServer(("0.0.0.0", port), _Health)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        print(f"[web] health endpoint listening on :{port}")
    except Exception as exc:  # noqa: BLE001 - never block the bot
        print(f"[web] health endpoint disabled: {exc}")


def _in_cloud() -> bool:
    """True only on a hosting platform, so a local run stays quiet."""
    import os

    return any(
        os.getenv(name)
        for name in ("PORT", "RENDER", "SPACE_ID", "DYNO", "KOYEB_APP_NAME")
    )


def main() -> None:
    if not config.BOT_TOKEN:
        print(
            "\n[!] TELEGRAM_BOT_TOKEN is missing.\n"
            "    1. Open Telegram, search @BotFather\n"
            "    2. Send /newbot and follow the steps\n"
            "    3. Put the token in the .env file next to bot.py\n"
        )
        return

    db.init_db()
    print(f"[db] using {'Postgres' if config.DB_URL else 'SQLite (' + config.DB_PATH + ')'}")

    _start_health_server() if _in_cloud() else None

    app = Application.builder().token(config.BOT_TOKEN).build()
    handlers.register(app)

    print("✅ PG Manager AI is running. Press Ctrl+C to stop.")
    # Keep queued updates: if the host was asleep or restarting, the owner's
    # message must still be answered when the bot comes back.
    app.run_polling(drop_pending_updates=False, allowed_updates=["message"])


if __name__ == "__main__":
    main()
