# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import secrets
from shared_client import app
from pyrogram import filters
from pyrogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup
from config import OWNER_ID
from utils.func import get_bot_settings
from utils.shortener import is_valid_url


async def _contact_buttons(primary_label: str, primary_callback: str) -> InlineKeyboardMarkup:
    settings = await get_bot_settings()
    join_link = settings.get("join_link", "")
    admin_contact = settings.get("admin_contact", "")
    rows = [[InlineKeyboardButton(primary_label, callback_data=primary_callback)]]
    link_row = []
    if is_valid_url(join_link):
        link_row.append(InlineKeyboardButton("📢 Join Channel", url=join_link))
    if is_valid_url(admin_contact):
        link_row.append(InlineKeyboardButton("💬 Contact Admin", url=admin_contact))
    if link_row:
        rows.append(link_row)
    return InlineKeyboardMarkup(rows)


async def _plan_text() -> str:
    settings = await get_bot_settings()
    freemium_limit = settings.get("freemium_limit", 0)
    premium_limit = settings.get("premium_limit", 500)
    return (
        "> 💰 **Plans & Batch Limits**:\n\n"
        f"🔓 **Freemium (Shortener Verified)**: Up to **{freemium_limit}** messages per batch.\n"
        f"💎 **Premium (Owner Added)**: Up to **{premium_limit}** messages per batch.\n\n"
        "💬 **How to buy Premium**: Contact the admin for premium access.\n"
        "📜 **Terms and Conditions**: Send /terms for details.\n"
    )


TERMS_TEXT = (
    "> 📜 **Terms and Conditions** 📜\n\n"
    "✨ We are not responsible for user deeds, and we do not promote copyrighted content. "
    "If any user engages in such activities, it is solely their responsibility.\n"
    "✨ Upon purchase, we do not guarantee the uptime, downtime, or the validity of the plan. "
    "__Authorization and banning of users are at our discretion.__\n"
    "✨ Payment to us **__does not guarantee__** authorization for the /batch command. "
    "All decisions regarding authorization are made at our discretion.\n"
)


@app.on_message(filters.command("set"))
async def set_commands_cmd(_, message):
    if not message.from_user:
        return
    if message.from_user.id not in OWNER_ID:
        await message.reply("You are not authorized to use this command.")
        return

    await app.set_bot_commands([
        BotCommand("start", "🚀 Start the bot"),
        BotCommand("batch", "🫠 Extract in bulk"),
        BotCommand("single", "🔗 Process a single link"),
        BotCommand("login", "🔑 Log into your Telegram account"),
        BotCommand("setbot", "🧸 Add your bot for handling files"),
        BotCommand("rembot", "🤨 Remove your custom bot"),
        BotCommand("logout", "🚪 Log out of your account"),
        BotCommand("adl", "👻 Download audio from supported sites"),
        BotCommand("dl", "💀 Download videos from supported sites"),
        BotCommand("status", "⌛ Check login & premium status"),
        BotCommand("add", "➕ Add user to premium (Owner)"),
        BotCommand("rem", "➖ Remove from premium (Owner)"),
        BotCommand("stats", "📊 Get bot stats (Owner)"),
        BotCommand("admin", "⚙️ Admin Settings panel (Owner)"),
        BotCommand("shortener", "🔗 URL shortener panel (Owner)"),
        BotCommand("genkeys", "🔐 Generate MASTER_KEY & IV_KEY (Owner)"),
        BotCommand("set", "🛠️ Set bot command menu (Owner)"),
        BotCommand("settings", "⚙️ Personalize things"),
        BotCommand("plan", "🗓️ Check premium plans"),
        BotCommand("terms", "🥺 Terms and conditions"),
        BotCommand("help", "❓ Command overview"),
        BotCommand("cancel", "🚫 Cancel login/batch/settings process"),
        BotCommand("stop", "🚫 Cancel active batch process"),
    ])

    await message.reply("✅ Commands configured successfully!")


@app.on_message(filters.command("genkeys") & filters.private)
async def genkeys_cmd(_, message):
    if not message.from_user:
        return
    if message.from_user.id not in OWNER_ID:
        await message.reply("You are not authorized to use this command.")
        return
    master_key = secrets.token_hex(16)
    iv_key = secrets.token_hex(8)
    await message.reply_text(
        "🔐 **New Encryption Keys Generated**\n\n"
        f"**MASTER_KEY:**\n`{master_key}`\n\n"
        f"**IV_KEY:**\n`{iv_key}`\n\n"
        "⚠️ **Steps:**\n"
        "1. Paste these into **Render Dashboard → Environment**.\n"
        "2. Do **not** change them later (changing invalidates saved user logins).\n"
        "3. Delete this message after copying for security.",
        protect_content=True,
    )


help_pages = [
    (
        "📝 **Bot Commands Overview (1/2)**:\n\n"
        "1. **/start**\n"
        "> Start the bot\n\n"
        "2. **/help**\n"
        "> Show all available commands\n\n"
        "3. **/login**\n"
        "> Log into the bot for private channel/group access\n\n"
        "4. **/logout**\n"
        "> Log out and delete your saved session\n\n"
        "5. **/setbot `<token>`**\n"
        "> Register your custom bot token (required for /single and /batch)\n\n"
        "6. **/rembot**\n"
        "> Remove your custom bot token\n\n"
        "7. **/single**\n"
        "> Process a single Telegram message link\n\n"
        "8. **/batch**\n"
        "> Bulk extraction for multiple consecutive posts\n\n"
        "9. **/cancel**\n"
        "> Cancel ongoing login, settings, or batch process\n\n"
        "10. **/stop**\n"
        "> Cancel active batch process\n"
    ),
    (
        "📝 **Bot Commands Overview (2/2)**:\n\n"
        "11. **/dl `<link>`**\n"
        "> Download videos from yt-dlp supported sites\n\n"
        "12. **/adl `<link>`**\n"
        "> Download audio (MP3) from yt-dlp supported sites\n\n"
        "13. **/settings**\n"
        "> Set Chat ID (or Topic), Rename Tag, Caption, Replace/Delete Words, Thumbnail, Session Login, Reset\n\n"
        "14. **/status**\n"
        "> Check login, custom bot, and premium status\n\n"
        "15. **/plan**\n"
        "> View premium plan details\n\n"
        "16. **/terms**\n"
        "> Terms and conditions\n\n"
        "17. **/add `<userID> <value> <unit>`** *(Owner)*\n"
        "> Grant premium subscription\n\n"
        "18. **/rem `<userID>`** *(Owner)*\n"
        "> Remove premium subscription\n\n"
        "19. **/stats** *(Owner)*\n"
        "> View bot user and batch statistics\n\n"
        "20. **/admin** *(Owner)*\n"
        "> Open Admin Settings (links, limits, tutorial & shortener)\n\n"
        "21. **/shortener** *(Owner)*\n"
        "> Open URL shortener ON/OFF, site/API & access hours panel\n\n"
        "22. **/genkeys** *(Owner)*\n"
        "> Generate new MASTER_KEY & IV_KEY for Render/env setup\n\n"
        "23. **/set** *(Owner)*\n"
        "> Configure the bot command menu in Telegram\n\n"
        "**__Powered by Team SPY__**"
    )
]


async def _help_keyboard(page_number: int) -> InlineKeyboardMarkup:
    settings = await get_bot_settings()
    join_link = settings.get("join_link", "")
    rows = []
    nav = []
    if page_number > 0:
        nav.append(InlineKeyboardButton("◀️ Previous", callback_data=f"help_prev_{page_number}"))
    if page_number < len(help_pages) - 1:
        nav.append(InlineKeyboardButton("Next ▶️", callback_data=f"help_next_{page_number}"))
    if nav:
        rows.append(nav)
    if is_valid_url(join_link):
        rows.append([InlineKeyboardButton("📢 Join Channel", url=join_link)])
    return InlineKeyboardMarkup(rows)


async def send_or_edit_help_page(_, message, page_number, edit=False):
    if page_number < 0 or page_number >= len(help_pages):
        return
    keyboard = await _help_keyboard(page_number)
    if edit:
        await message.edit_text(help_pages[page_number], reply_markup=keyboard)
    else:
        await message.reply(help_pages[page_number], reply_markup=keyboard)


@app.on_message(filters.command("help"))
async def help_cmd(client, message):
    if not message.from_user:
        return
    await send_or_edit_help_page(client, message, 0, edit=False)


@app.on_callback_query(filters.regex(r"^start_help$"))
async def help_button_callback(client, callback_query):
    if not callback_query.from_user or not callback_query.message:
        return
    await callback_query.answer()
    await send_or_edit_help_page(client, callback_query.message, 0, edit=False)


@app.on_callback_query(filters.regex(r"^help_(prev|next)_(\d+)$"))
async def on_help_navigation(client, callback_query):
    parts = callback_query.data.split("_")
    action, page_number = parts[1], int(parts[2])

    if action == "prev":
        page_number -= 1
    elif action == "next":
        page_number += 1

    if 0 <= page_number < len(help_pages):
        await send_or_edit_help_page(client, callback_query.message, page_number, edit=True)
    await callback_query.answer()


@app.on_message(filters.command("terms") & filters.private)
async def terms(client, message):
    await message.reply_text(TERMS_TEXT, reply_markup=await _contact_buttons("📋 See Plans", "see_plan"))


@app.on_message(filters.command("plan") & filters.private)
async def plan(client, message):
    await message.reply_text(await _plan_text(), reply_markup=await _contact_buttons("📜 See Terms", "see_terms"))


@app.on_callback_query(filters.regex(r"^see_plan$"))
async def see_plan(client, callback_query):
    await callback_query.message.edit_text(await _plan_text(), reply_markup=await _contact_buttons("📜 See Terms", "see_terms"))
    await callback_query.answer()


@app.on_callback_query(filters.regex(r"^see_terms$"))
async def see_terms(client, callback_query):
    await callback_query.message.edit_text(TERMS_TEXT, reply_markup=await _contact_buttons("📋 See Plans", "see_plan"))
    await callback_query.answer()
