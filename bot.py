"""Entry point: start the Telegram bot."""
import logging
import sys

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

    app = Application.builder().token(config.BOT_TOKEN).build()
    handlers.register(app)

    print("✅ PG Manager AI is running. Press Ctrl+C to stop.")
    app.run_polling(drop_pending_updates=True, allowed_updates=["message"])


if __name__ == "__main__":
    main()
