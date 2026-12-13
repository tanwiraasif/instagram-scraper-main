"""Telegram bot front-end for the instagram-scraper package.

Setup:
  1. Create a bot with @BotFather on Telegram, copy its token.
  2. Store tokens in a local .env file (gitignored - never pushed):
       pip install python-dotenv
       nano .env
     with these two lines:
       TELEGRAM_BOT_TOKEN=123456:AAA...
       BRIGHTDATA_API_TOKEN=YOUR_BRIGHT_DATA_KEY
     (or export both variables instead of using a .env file)
  3. pip install python-telegram-bot brightdata-sdk rich
  4. python bot.py

Commands:
  /start                 what this bot does
  /scrape nasa natgeo    recent posts per handle (default 5, ~1-3 min each)
  /limit 10              posts per handle for your next /scrape
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import sys
from pathlib import Path

# Lets `python bot.py` work without installing the package first.
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

try:  # optional: load tokens from a local .env file (gitignored, never pushed)
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from instagram_scraper.scrape import client_context, scrape_handle

log = logging.getLogger(__name__)

DEFAULT_LIMIT = 5


def run_scrape(handles: list[str], limit: int):
    """Blocking scrape, run in a worker thread.

    SyncBrightDataClient builds its own event loop in __enter__, so it must
    not run on the bot's asyncio thread; asyncio.to_thread keeps it separate.
    """
    outcomes = []
    with client_context() as client:
        for handle in handles:
            outcomes.append(scrape_handle(client, handle, limit))
    return outcomes


def token_hint(outcomes) -> str:
    """Point at the fix when every handle failed on a missing API token."""
    if outcomes and all(not o.ok and "token" in str(o.error).lower() for o in outcomes):
        return "\n\nEvery request failed: is BRIGHTDATA_API_TOKEN set?"
    return ""


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Instagram scraper bot.\n\n"
        "/scrape nasa natgeo - recent posts (5 each, 1-3 min per account)\n"
        "/limit 10 - how many posts per handle next time"
    )


async def limit(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    try:
        value = int(context.args[0])
        if value < 1:
            raise ValueError
    except (IndexError, ValueError):
        await update.message.reply_text("Usage: /limit 10")
        return
    context.user_data["limit"] = value
    await update.message.reply_text(f"Next /scrape will fetch up to {value} posts per handle.")


async def scrape(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    handles = [arg.lstrip("@") for arg in context.args]
    if not handles:
        await update.message.reply_text("Usage: /scrape nasa [natgeo ...]")
        return
    per_handle = context.user_data.get("limit", DEFAULT_LIMIT)
    pretty = ", ".join(f"@{h}" for h in handles)
    msg = await update.message.reply_text(
        f"Fetching up to {per_handle} posts for {pretty}...\n"
        "Usually 1-3 minutes per account."
    )
    try:
        outcomes = await asyncio.to_thread(run_scrape, handles, per_handle)
    except Exception as exc:  # client_context can still raise outside scrape_handle
        log.exception("scrape crashed")
        await msg.edit_text(f"Scrape crashed: {type(exc).__name__}: {exc}")
        return

    lines = [o.line() for o in outcomes]
    total = sum(len(o.posts) for o in outcomes)
    await msg.edit_text("\n".join(lines) + f"\n\n{total} posts in total.{token_hint(outcomes)}")

    if total:
        document = {
            "handles": [{"handle": o.handle, "posts": o.posts} for o in outcomes]
        }
        await update.message.reply_document(
            document=io.BytesIO(json.dumps(document, indent=2).encode("utf-8")),
            filename="instagram.json",
            caption="Full results as JSON.",
        )


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        raise SystemExit("TELEGRAM_BOT_TOKEN is not set. Get one from @BotFather.")
    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("limit", limit))
    app.add_handler(CommandHandler("scrape", scrape))
    app.run_polling()


if __name__ == "__main__":
    main()
