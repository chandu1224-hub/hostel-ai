"""Entry point: start the Telegram bot."""
import logging
import os
import sys
import threading
import time
import urllib.request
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


STARTED = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())


class _Health(BaseHTTPRequestHandler):
    """Small 200 OK endpoint so cloud hosts know the bot is alive."""

    def do_GET(self):  # noqa: N802
        body = f"PG Manager AI is running (since {STARTED})\n".encode()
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
    return any(
        os.getenv(name)
        for name in ("PORT", "RENDER", "SPACE_ID", "DYNO", "KOYEB_APP_NAME")
    )


def _self_ping_url() -> str:
    """The bot's own public address, if the host tells us."""
    url = os.getenv("RENDER_EXTERNAL_URL") or os.getenv("PUBLIC_URL")
    if url:
        return url.rstrip("/") + "/"
    host = os.getenv("RENDER_EXTERNAL_HOSTNAME")
    return f"https://{host}/" if host else ""


def _start_self_ping() -> None:
    """Free hosts sleep after ~15 min without web traffic.

    The bot pings its own public URL every 5 minutes, which counts as an
    incoming request and keeps the instance awake with no extra account.
    """
    url = _self_ping_url()
    if not url:
        return

    def loop() -> None:
        time.sleep(45)  # let the app finish starting first
        while True:
            try:
                with urllib.request.urlopen(url, timeout=30) as response:
                    response.read(1)
            except Exception as exc:  # noqa: BLE001 - keep pinging
                print(f"[keepalive] ping failed: {exc}")
            time.sleep(300)  # every 5 minutes

    threading.Thread(target=loop, daemon=True).start()
    print(f"[keepalive] self-ping every 5 min -> {url}")


def main() -> None:
    if not config.BOT_TOKEN:
        print(
            "\n[!] TELEGRAM_BOT_TOKEN is missing.\n"
            "    1. Open Telegram, search @BotFather\n"
            "    2. Send /newbot and follow the steps\n"
            "    3. Put the token in the .env file next to bot.py\n"
        )
        return

    if not config.OWNER_CHAT_ID:
        print(
            "\n[!] OWNER_CHAT_ID is missing — refusing to start.\n"
            "    Set OWNER_CHAT_ID in .env to your Telegram chat ID.\n"
        )
        return

    db.init_db()
    print(f"[db] using {'Postgres' if config.DB_URL else 'SQLite (' + config.DB_PATH + ')'}")

    if _in_cloud():
        _start_health_server()
        _start_self_ping()

    app = Application.builder().token(config.BOT_TOKEN).build()
    handlers.register(app)

    print("✅ PG Manager AI is running. Press Ctrl+C to stop.")
    # Keep queued updates: if the host was asleep or restarting, the owner's
    # message must still be answered when the bot comes back.
    app.run_polling(drop_pending_updates=False, allowed_updates=["message", "callback_query"])


if __name__ == "__main__":
    main()
