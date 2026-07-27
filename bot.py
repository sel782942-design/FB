"""
Telegram Ads Campaign Assistant
--------------------------------
A helper bot for people who advertise via ads.telegram.org.

IMPORTANT: ads.telegram.org has no public API. This bot does NOT create,
submit, or manage campaigns on the platform automatically — that would
require automating a login/dashboard, which violates Telegram's Terms
of Service and can get accounts restricted.

Instead, this bot helps you PREPARE everything you need, in the exact
format the ads.telegram.org dashboard expects, so you can paste it in
manually in seconds:
  - Draft & store multiple ad variants (title, text, CTA link)
  - Validate against ads.telegram.org's rules (char limits, link format)
  - Estimate reach from a CPM + budget
  - Keep a simple status tracker (draft / launched / paused)

Commands:
  /start      - welcome & instructions
  /newad      - start drafting a new ad (guided, step by step)
  /myads      - list your saved ad drafts
  /budget     - quick reach estimate: /budget <cpm_usd> <budget_usd>
  /cancel     - cancel the current draft flow
  /help       - show this help again
"""

import logging
import re
import sqlite3
from contextlib import closing
from datetime import datetime

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    ConversationHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# --------------------------------------------------------------------------
# Config
# --------------------------------------------------------------------------
BOT_TOKEN = "PUT_YOUR_BOT_TOKEN_HERE"  # get this from @BotFather
DB_PATH = "ads.db"

# ads.telegram.org practical limits (title/text length rules used by the
# platform's ad creation form)
TITLE_MAX_LEN = 160
TEXT_MAX_LEN = 160

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

# Conversation states
TITLE, TEXT, URL, CPM, BUDGET, CONFIRM = range(6)


# --------------------------------------------------------------------------
# Database helpers
# --------------------------------------------------------------------------
def init_db():
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ads (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                text TEXT NOT NULL,
                url TEXT NOT NULL,
                cpm REAL,
                budget REAL,
                status TEXT DEFAULT 'draft',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def save_ad(user_id, title, text, url, cpm, budget):
    with closing(sqlite3.connect(DB_PATH)) as conn:
        cur = conn.execute(
            """
            INSERT INTO ads (user_id, title, text, url, cpm, budget, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'draft', ?)
            """,
            (user_id, title, text, url, cpm, budget, datetime.utcnow().isoformat()),
        )
        conn.commit()
        return cur.lastrowid


def get_ads(user_id):
    with closing(sqlite3.connect(DB_PATH)) as conn:
        cur = conn.execute(
            "SELECT id, title, status FROM ads WHERE user_id = ? ORDER BY id DESC",
            (user_id,),
        )
        return cur.fetchall()


def get_ad(ad_id, user_id):
    with closing(sqlite3.connect(DB_PATH)) as conn:
        cur = conn.execute(
            "SELECT id, title, text, url, cpm, budget, status FROM ads WHERE id = ? AND user_id = ?",
            (ad_id, user_id),
        )
        return cur.fetchone()


def delete_ad(ad_id, user_id):
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.execute("DELETE FROM ads WHERE id = ? AND user_id = ?", (ad_id, user_id))
        conn.commit()


def set_status(ad_id, user_id, status):
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.execute(
            "UPDATE ads SET status = ? WHERE id = ? AND user_id = ?",
            (status, ad_id, user_id),
        )
        conn.commit()


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
def valid_telegram_link(url: str) -> bool:
    """ads.telegram.org only accepts links to a Telegram chat/bot, e.g.
    t.me/name or @name -- not external websites."""
    url = url.strip()
    return bool(re.match(r"^(https?://)?t\.me/[A-Za-z0-9_]{4,}$", url)) or bool(
        re.match(r"^@[A-Za-z0-9_]{4,}$", url)
    )


# --------------------------------------------------------------------------
# Handlers - basic commands
# --------------------------------------------------------------------------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "👋 Welcome to your Telegram Ads Campaign Assistant.\n\n"
        "Heads up: ads.telegram.org has no public API, so this bot can't "
        "submit campaigns for you automatically. What it *does* do is help "
        "you draft, validate, and organize your ads so pasting them into "
        "the official dashboard (ads.telegram.org) takes seconds.\n\n"
        "Commands:\n"
        "/newad – draft a new ad\n"
        "/myads – view your saved drafts\n"
        "/budget <cpm> <budget> – estimate reach\n"
        "/cancel – cancel current draft\n"
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await start(update, context)


async def budget_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args
    if len(args) != 2:
        await update.message.reply_text("Usage: /budget <cpm_usd> <budget_usd>\nExample: /budget 2.5 100")
        return
    try:
        cpm = float(args[0])
        budget = float(args[1])
    except ValueError:
        await update.message.reply_text("Both values must be numbers, e.g. /budget 2.5 100")
        return
    if cpm <= 0:
        await update.message.reply_text("CPM must be greater than 0.")
        return
    est_views = (budget / cpm) * 1000
    await update.message.reply_text(
        f"💰 Budget: ${budget:.2f}\n📈 CPM: ${cpm:.2f}\n"
        f"👁 Estimated views: ~{est_views:,.0f}\n\n"
        "(Actual delivery on ads.telegram.org depends on auction pricing "
        "and targeting, so treat this as a rough estimate.)"
    )


# --------------------------------------------------------------------------
# Handlers - /newad conversation
# --------------------------------------------------------------------------
async def newad_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["draft"] = {}
    await update.message.reply_text(
        f"Let's draft a new ad. Step 1/5.\n\nSend the *title* (max {TITLE_MAX_LEN} chars):",
        parse_mode="Markdown",
    )
    return TITLE


async def newad_title(update: Update, context: ContextTypes.DEFAULT_TYPE):
    title = update.message.text.strip()
    if len(title) > TITLE_MAX_LEN:
        await update.message.reply_text(
            f"Too long ({len(title)}/{TITLE_MAX_LEN} chars). Send a shorter title:"
        )
        return TITLE
    context.user_data["draft"]["title"] = title
    await update.message.reply_text(f"Step 2/5. Send the *ad text* (max {TEXT_MAX_LEN} chars):", parse_mode="Markdown")
    return TEXT


async def newad_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.message.text.strip()
    if len(text) > TEXT_MAX_LEN:
        await update.message.reply_text(
            f"Too long ({len(text)}/{TEXT_MAX_LEN} chars). Send shorter text:"
        )
        return TEXT
    context.user_data["draft"]["text"] = text
    await update.message.reply_text(
        "Step 3/5. Send the destination link.\n"
        "Must be a Telegram chat/bot, e.g. `t.me/yourchannel` or `@yourbot` "
        "(ads.telegram.org does not allow external website links):",
        parse_mode="Markdown",
    )
    return URL


async def newad_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    url = update.message.text.strip()
    if not valid_telegram_link(url):
        await update.message.reply_text(
            "That doesn't look like a valid Telegram link. Use the format "
            "`t.me/yourchannel` or `@yourbot`:",
            parse_mode="Markdown",
        )
        return URL
    context.user_data["draft"]["url"] = url
    await update.message.reply_text("Step 4/5. Send your target CPM in USD (e.g. 2.50):")
    return CPM


async def newad_cpm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        cpm = float(update.message.text.strip())
        if cpm <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("Please send a positive number, e.g. 2.50:")
        return CPM
    context.user_data["draft"]["cpm"] = cpm
    await update.message.reply_text("Step 5/5. Send your total budget in USD (e.g. 100):")
    return BUDGET


async def newad_budget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        budget = float(update.message.text.strip())
        if budget <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("Please send a positive number, e.g. 100:")
        return BUDGET
    context.user_data["draft"]["budget"] = budget
    d = context.user_data["draft"]
    est_views = (d["budget"] / d["cpm"]) * 1000

    preview = (
        "📋 *Ready to save this draft?*\n\n"
        f"*Title:* {d['title']}\n"
        f"*Text:* {d['text']}\n"
        f"*Link:* {d['url']}\n"
        f"*CPM:* ${d['cpm']:.2f}\n"
        f"*Budget:* ${d['budget']:.2f}\n"
        f"*Est. views:* ~{est_views:,.0f}\n\n"
        "Reply `yes` to save, or `no` to discard."
    )
    await update.message.reply_text(preview, parse_mode="Markdown")
    return CONFIRM


async def newad_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    answer = update.message.text.strip().lower()
    if answer not in ("yes", "y"):
        context.user_data.pop("draft", None)
        await update.message.reply_text("Discarded. Run /newad to start again.")
        return ConversationHandler.END

    d = context.user_data["draft"]
    ad_id = save_ad(update.effective_user.id, d["title"], d["text"], d["url"], d["cpm"], d["budget"])
    context.user_data.pop("draft", None)
    await update.message.reply_text(
        f"✅ Saved as draft #{ad_id}. Use /myads anytime to view, copy, or delete it.\n\n"
        "To actually launch it: open ads.telegram.org → Create Ad → paste the "
        "title/text/link/CPM/budget from the draft."
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("draft", None)
    await update.message.reply_text("Cancelled.")
    return ConversationHandler.END


# --------------------------------------------------------------------------
# Handlers - /myads list & actions
# --------------------------------------------------------------------------
async def myads(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ads = get_ads(update.effective_user.id)
    if not ads:
        await update.message.reply_text("You have no saved ads yet. Use /newad to create one.")
        return
    keyboard = [
        [InlineKeyboardButton(f"#{ad_id} · {title} [{status}]", callback_data=f"view:{ad_id}")]
        for ad_id, title, status in ads
    ]
    await update.message.reply_text(
        "📂 Your ad drafts:", reply_markup=InlineKeyboardMarkup(keyboard)
    )


async def on_view(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    ad_id = int(query.data.split(":")[1])
    ad = get_ad(ad_id, update.effective_user.id)
    if not ad:
        await query.edit_message_text("Ad not found (maybe already deleted).")
        return
    _id, title, text, url, cpm, budget, status = ad
    body = (
        f"📄 *Ad #{_id}* [{status}]\n\n"
        f"*Title:* {title}\n"
        f"*Text:* {text}\n"
        f"*Link:* {url}\n"
        f"*CPM:* ${cpm:.2f}\n"
        f"*Budget:* ${budget:.2f}\n\n"
        "Copy the fields above into ads.telegram.org's *Create Ad* form."
    )
    keyboard = [
        [
            InlineKeyboardButton("✅ Mark launched", callback_data=f"status:{_id}:launched"),
            InlineKeyboardButton("⏸ Mark paused", callback_data=f"status:{_id}:paused"),
        ],
        [InlineKeyboardButton("🗑 Delete", callback_data=f"delete:{_id}")],
        [InlineKeyboardButton("⬅ Back", callback_data="back")],
    ]
    await query.edit_message_text(body, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))


async def on_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    _, ad_id, status = query.data.split(":")
    set_status(int(ad_id), update.effective_user.id, status)
    await query.answer(f"Marked as {status}", show_alert=False)
    await on_view(update, context)


async def on_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    ad_id = int(query.data.split(":")[1])
    delete_ad(ad_id, update.effective_user.id)
    await query.edit_message_text(f"🗑 Ad #{ad_id} deleted.")


async def on_back(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    ads = get_ads(update.effective_user.id)
    if not ads:
        await query.edit_message_text("You have no saved ads yet. Use /newad to create one.")
        return
    keyboard = [
        [InlineKeyboardButton(f"#{ad_id} · {title} [{status}]", callback_data=f"view:{ad_id}")]
        for ad_id, title, status in ads
    ]
    await query.edit_message_text("📂 Your ad drafts:", reply_markup=InlineKeyboardMarkup(keyboard))


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    conv = ConversationHandler(
        entry_points=[CommandHandler("newad", newad_start)],
        states={
            TITLE: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_title)],
            TEXT: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_text)],
            URL: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_url)],
            CPM: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_cpm)],
            BUDGET: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_budget)],
            CONFIRM: [MessageHandler(filters.TEXT & ~filters.COMMAND, newad_confirm)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("budget", budget_cmd))
    app.add_handler(CommandHandler("myads", myads))
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(on_view, pattern=r"^view:\d+$"))
    app.add_handler(CallbackQueryHandler(on_status, pattern=r"^status:\d+:\w+$"))
    app.add_handler(CallbackQueryHandler(on_delete, pattern=r"^delete:\d+$"))
    app.add_handler(CallbackQueryHandler(on_back, pattern=r"^back$"))

    logger.info("Bot starting...")
    app.run_polling()


if __name__ == "__main__":
    main()
