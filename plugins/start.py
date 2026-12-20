# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

from shared_client import app
from pyrogram import filters
from pyrogram.enums import ChatMemberStatus
from pyrogram.errors import UserNotParticipant
from pyrogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup
from config import OWNER_ID, FORCE_SUB, ADMIN_CONTACT, PREMIUM_LIMIT


def _is_valid_url(url: str) -> bool:
    return bool(url and url.startswith(("http://", "https://", "tg://")))


def _contact_buttons(primary_label: str, primary_callback: str):
    rows = [[InlineKeyboardButton(primary_label, callback_data=primary_callback)]]
    if _is_valid_url(ADMIN_CONTACT):
        rows.append([InlineKeyboardButton("💬 Contact Now", url=ADMIN_CONTACT)])
    return InlineKeyboardMarkup(rows)


def _plan_text() -> str:
    return (
        "> 💰 **Premium Plans**:\n\n"
        f"📥 **Batch Limit**: Up to **{PREMIUM_LIMIT}** messages per batch.\n"
        "💬 **How to buy**: Contact the admin for premium access.\n"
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


async def subscribe(client, message):
    if not message.from_user:
        return 1
    if FORCE_SUB:
        try:
            user = await client.get_chat_member(FORCE_SUB, message.from_user.id)
            if user.status == ChatMemberStatus.BANNED:
                await message.reply_text("You are Banned. Contact -- Team SPY")
                return 1
        except UserNotParticipant:
            link = await client.export_chat_invite_link(FORCE_SUB)
            caption = "Join our channel to use the bot"
            await message.reply_photo(
                photo="https://graph.org/file/d44f024a08ded19452152.jpg",
                caption=caption,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("Join Now...", url=f"{link}")]])
            )
            return 1
        except Exception as ggn:
            await message.reply_text(f"Something went wrong. Contact admins with: {ggn}")
            return 1
    return 0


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
        BotCommand("settings", "⚙️ Personalize things"),
        BotCommand("plan", "🗓️ Check premium plans"),
        BotCommand("terms", "🥺 Terms and conditions"),
        BotCommand("help", "❓ Command overview"),
        BotCommand("cancel", "🚫 Cancel login/batch/settings process"),
        BotCommand("stop", "🚫 Cancel active batch process"),
    ])

    await message.reply("✅ Commands configured successfully!")


help_pages = [
    (
        "📝 **Bot Commands Overview (1/2)**:\n\n"
        "1. **/login**\n"
        "> Log into the bot for private channel/group access\n\n"
        "2. **/setbot `<token>`**\n"
        "> Register your custom bot token (required for /single and /batch)\n\n"
        "3. **/rembot**\n"
        "> Remove your custom bot token\n\n"
        "4. **/single**\n"
        "> Process a single Telegram message link\n\n"
        "5. **/batch**\n"
        "> Bulk extraction for multiple consecutive posts\n\n"
        "6. **/dl `<link>`**\n"
        "> Download videos from yt-dlp supported sites\n\n"
        "7. **/adl `<link>`**\n"
        "> Download audio (MP3) from yt-dlp supported sites\n\n"
        "8. **/cancel** | **/stop**\n"
        "> Cancel ongoing login, settings, or batch process\n"
    ),
    (
        "📝 **Bot Commands Overview (2/2)**:\n\n"
        "9. **/logout**\n"
        "> Log out and delete your saved session\n\n"
        "10. **/status**\n"
        "> Check login, custom bot, and premium status\n\n"
        "11. **/plan**\n"
        "> View premium plan details\n\n"
        "12. **/add `<userID> <value> <unit>`** *(Owner)*\n"
        "> Grant premium subscription\n\n"
        "13. **/rem `<userID>`** *(Owner)*\n"
        "> Remove premium subscription\n\n"
        "14. **/stats** *(Owner)*\n"
        "> View bot user and batch statistics\n\n"
        "15. **/terms**\n"
        "> Terms and conditions\n\n"
        "16. **/settings**\n"
        "> Set Chat ID (or Topic), Rename Tag, Caption, Replace/Delete Words, Thumbnail, Session Login, Reset\n\n"
        "**__Powered by Team SPY__**"
    )
]


def _help_keyboard(page_number: int) -> InlineKeyboardMarkup:
    buttons = []
    if page_number > 0:
        buttons.append(InlineKeyboardButton("◀️ Previous", callback_data=f"help_prev_{page_number}"))
    if page_number < len(help_pages) - 1:
        buttons.append(InlineKeyboardButton("Next ▶️", callback_data=f"help_next_{page_number}"))
    return InlineKeyboardMarkup([buttons])


async def send_or_edit_help_page(_, message, page_number, edit=False):
    if page_number < 0 or page_number >= len(help_pages):
        return
    keyboard = _help_keyboard(page_number)
    if edit:
        await message.edit_text(help_pages[page_number], reply_markup=keyboard)
    else:
        await message.reply(help_pages[page_number], reply_markup=keyboard)


@app.on_message(filters.command("help"))
async def help_cmd(client, message):
    if not message.from_user:
        return
    join = await subscribe(client, message)
    if join == 1:
        return
    await send_or_edit_help_page(client, message, 0, edit=False)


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
    await message.reply_text(TERMS_TEXT, reply_markup=_contact_buttons("📋 See Plans", "see_plan"))


@app.on_message(filters.command("plan") & filters.private)
async def plan(client, message):
    await message.reply_text(_plan_text(), reply_markup=_contact_buttons("📜 See Terms", "see_terms"))


@app.on_callback_query(filters.regex(r"^see_plan$"))
async def see_plan(client, callback_query):
    await callback_query.message.edit_text(_plan_text(), reply_markup=_contact_buttons("📜 See Terms", "see_terms"))
    await callback_query.answer()


@app.on_callback_query(filters.regex(r"^see_terms$"))
async def see_terms(client, callback_query):
    await callback_query.message.edit_text(TERMS_TEXT, reply_markup=_contact_buttons("📋 See Plans", "see_plan"))
    await callback_query.answer()
