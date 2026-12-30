# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import html
import secrets
from shared_client import app
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import BotCommand
from config import OWNER_ID
from utils.func import get_bot_settings
from utils.shortener import is_valid_url
from utils.ui import (
    STYLE_DANGER,
    STYLE_PRIMARY,
    STYLE_SUCCESS,
    btn,
    edit_styled_message,
    send_styled_message,
)


async def _contact_buttons(
    primary_label: str,
    primary_callback: str,
    primary_style: str = STYLE_PRIMARY,
) -> list[list[dict]]:
    settings = await get_bot_settings()
    join_link = settings.get("join_link", "")
    admin_contact = settings.get("admin_contact", "")
    rows = [[
        btn(primary_label, callback_data=primary_callback, style=primary_style),
        btn("🔙 Back", callback_data="start_home", style=STYLE_PRIMARY),
    ]]
    link_row = []
    if is_valid_url(join_link):
        link_row.append(btn("📢 Join Channel", url=join_link, style=STYLE_PRIMARY))
    if is_valid_url(admin_contact):
        link_row.append(btn("💋 Contact Admin", url=admin_contact, style=STYLE_DANGER))
    if link_row:
        rows.append(link_row)
    return rows


async def _plan_text() -> str:
    settings = await get_bot_settings()
    freemium_limit = settings.get("freemium_limit", 0)
    premium_limit = settings.get("premium_limit", 500)
    return (
        "💎 <b>Mere VIP &amp; Free Plans, Jaan~</b> 💋\n"
        "<i>┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄</i>\n"
        "<i>Batao cutie, mujhse kitna kaam karwana hai? 😉</i>\n\n"
        "<blockquote>"
        f"🔓 <b>Freemium (Shortener Verified):</b> Ek baar mein up to <code>{freemium_limit}</code> messages\n"
        f"💎 <b>Premium (Owner VIP):</b> Ek baar mein up to <code>{premium_limit}</code> messages + Turbo speed ⚡"
        "</blockquote>\n\n"
        "💌 <b>VIP Access kaise milega?</b>\n"
        "Mere Admin ko pyaar se message karo aur apni VIP seat book kar lo 😘\n"
        "📜 <i>Rules padhne ho toh</i> <code>/terms</code> <i>dabao, sweetie~</i>"
    )


TERMS_TEXT = (
    "📜 <b>Meri Chhoti Si Shartein (Terms)</b> 🌸\n"
    "<i>┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄</i>\n"
    "<i>Pyaar apni jagah hai jaan, par kuch cute rules toh maanne padenge na~ 😉</i>\n\n"
    "<blockquote>"
    "✨ <b>1.</b> Tum jo bhi content save karte ho uski zimmedari sirf tumhari hai — hum copyrighted content promote nahi karte.\n"
    "✨ <b>2.</b> Plan lene ke baad uptime, downtime ya validity ki 100% guarantee nahi hoti — access &amp; ban decisions admin ke paas rehte hain.\n"
    "✨ <b>3.</b> Payment karne ka matlab automatic <code>/batch</code> authorization guarantee nahi hai — final approval admin ka hoga 💕"
    "</blockquote>"
)


@app.on_message(filters.command("set"))
async def set_commands_cmd(_, message):
    if not message.from_user:
        return
    if message.from_user.id not in OWNER_ID:
        await message.reply("😉 Aww cutie, yeh command sirf mere boss ke liye reserved hai~")
        return

    await app.set_bot_commands([
        BotCommand("start", "💋 Mujhse pyaar se milo"),
        BotCommand("batch", "📦 Ek saath dher saari files lo"),
        BotCommand("single", "🔗 Koi ek link save karo jaan"),
        BotCommand("login", "🔑 Mere aur kareeb aao (Login)"),
        BotCommand("setbot", "🤖 Apna custom bot jodo"),
        BotCommand("rembot", "💔 Custom bot hatao"),
        BotCommand("logout", "🚪 Thodi der ke liye alvida"),
        BotCommand("adl", "🎵 Cute MP3 gaane download karo"),
        BotCommand("dl", "🎬 YT/Insta videos le lo baby"),
        BotCommand("status", "💖 Apna VIP & login status dekho"),
        BotCommand("add", "➕ Kisi ko VIP banao (Owner)"),
        BotCommand("rem", "➖ VIP pass hatao (Owner)"),
        BotCommand("stats", "📊 Bot stats dekho (Owner)"),
        BotCommand("admin", "👑 Admin lounge kholo (Owner)"),
        BotCommand("shortener", "🔗 Shortener panel (Owner)"),
        BotCommand("genkeys", "🔐 Encryption keys banao (Owner)"),
        BotCommand("set", "🛠️ Command menu set karo (Owner)"),
        BotCommand("settings", "🎀 Mere saath settings sajao"),
        BotCommand("plan", "💎 Mere VIP plans dekho"),
        BotCommand("refer", "🎁 Doston ko bulao aur VIP paao"),
        BotCommand("id", "🆔 Apna User / Chat / Topic ID jaano"),
        BotCommand("terms", "📜 Meri chhoti si shartein"),
        BotCommand("help", "💌 Meri help guide kholo"),
        BotCommand("ban", "🚫 User ban karo (Owner)"),
        BotCommand("unban", "✅ User unban karo (Owner)"),
        BotCommand("broadcast", "📣 Sabko message bhejo (Owner)"),
        BotCommand("cancel", "🚫 Ongoing kaam roko cutie"),
        BotCommand("stop", "🛑 Chal raha batch roko"),
    ])

    await message.reply("💋 **Done boss!** Saare commands menu mein saj gaye hain~ ✨")


@app.on_message(filters.command("genkeys") & filters.private)
async def genkeys_cmd(_, message):
    if not message.from_user:
        return
    if message.from_user.id not in OWNER_ID:
        await message.reply("😉 Aww sweetheart, yeh secret keys sirf boss ke liye hain~")
        return
    master_key = secrets.token_hex(16)
    iv_key = secrets.token_hex(8)
    await message.reply_text(
        "🔐 <b>Nayi Encryption Keys Ready Hain, Boss~</b> ✨\n"
        "<i>┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄</i>\n\n"
        f"🔑 <b>MASTER_KEY:</b>\n<code>{master_key}</code>\n\n"
        f"🧂 <b>IV_KEY:</b>\n<code>{iv_key}</code>\n\n"
        "<blockquote>"
        "⚠️ <b>Important Steps:</b>\n"
        "1. Inhe <b>Render Dashboard → Environment</b> mein paste karein.\n"
        "2. Baad mein mat badalna (badalne se saved user logins invalid ho jayenge).\n"
        "3. Copy karne ke baad security ke liye yeh message delete kar dein 💋"
        "</blockquote>",
        parse_mode=ParseMode.HTML,
        protect_content=True,
    )


help_pages = [
    (
        "💌 <b>Meri Sweetheart Guide — Page 1/2</b> 💋\n"
        "<i>┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄</i>\n"
        "<i>Kahi kho gaye, handsome? Chalo main haath pakad ke samjhati hoon~ 😘</i>\n\n"
        "<blockquote>"
        "1. <b>/start</b> — Mujhe pyaar se bulao ✨\n"
        "2. <b>/help</b> — Yeh pyari si guide dekho 💌\n"
        "3. <b>/login</b> — Private channels ke liye mere paas login karo 🔑\n"
        "4. <b>/logout</b> — Apna saved session delete karo 🚪\n"
        "5. <b>/setbot</b> <code>&lt;token&gt;</code> — Apna custom bot add karo (/single &amp; /batch ke liye) 🤖\n"
        "6. <b>/rembot</b> — Apna custom bot token hatao 💔\n"
        "7. <b>/single</b> — Koi ek Telegram post chupke se save karo 🔗\n"
        "8. <b>/batch</b> — Ek saath dher saari posts extract karo 📦\n"
        "9. <b>/cancel</b> — Chal raha login/settings/batch roko 🚫\n"
        "10. <b>/stop</b> — Active batch ko pyaar se roko 🛑"
        "</blockquote>"
    ),
    (
        "💌 <b>Meri Sweetheart Guide — Page 2/2</b> ✨\n"
        "<i>┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄</i>\n"
        "<i>Aur bhi bahut kuch hai mere paas sirf tumhare liye, jaan~ 😉</i>\n\n"
        "<blockquote>"
        "11. <b>/dl</b> <code>&lt;link&gt;</code> — YT, Insta, FB videos quality choose karke download karo (1080p/720p/480p/MP3) 🎬\n"
        "12. <b>/adl</b> <code>&lt;link&gt;</code> — Seedha MP3 audio nikaal lo 🎵\n"
        "13. <b>/settings</b> — Chat ID/Topic, Rename Tag, Caption, Words, Thumbnail, ZIP Mode sajao 🎀\n"
        "14. <b>/status</b> — Apna login, custom bot &amp; VIP status dekho 💖\n"
        "15. <b>/plan</b> — Mere VIP &amp; Free plans check karo 💎\n"
        "16. <b>/refer</b> — Doston ko invite karke free VIP kamao 🎁\n"
        "17. <b>/id</b> — Apna User ID, Chat ID &amp; Forum Topic ID nikaalo 🆔\n"
        "18. <b>/terms</b> — Meri chhoti si shartein padho 📜\n"
        "💡 <i>Tip: Seedha Telegram link ya YT/Insta link bhej do — main khud samajh jaungi 😉</i>"
        "</blockquote>\n\n"
        "👑 <b>Boss Only Commands:</b>\n"
        "<code>/add</code> • <code>/rem</code> • <code>/stats</code> • <code>/admin</code> • <code>/ban</code> • <code>/unban</code> • <code>/broadcast</code> • <code>/shortener</code> • <code>/genkeys</code> • <code>/set</code>\n\n"
        "🌸 <i>Hamesha tumhari,</i> <b>LEO EXTRACTOR 💋</b>"
    ),
]


async def _help_keyboard(page_number: int) -> list[list[dict]]:
    settings = await get_bot_settings()
    join_link = settings.get("join_link", "")
    admin_contact = settings.get("admin_contact", "")
    rows = []
    nav = []
    if page_number > 0:
        nav.append(btn("◀️ Previous", callback_data=f"help_prev_{page_number}", style=STYLE_PRIMARY))
    if page_number < len(help_pages) - 1:
        nav.append(btn("Next ▶️", callback_data=f"help_next_{page_number}", style=STYLE_SUCCESS))
    nav.append(btn("🔙 Back", callback_data="start_home", style=STYLE_PRIMARY))
    rows.append(nav)
    links = []
    if is_valid_url(join_link):
        links.append(btn("📢 Join Channel", url=join_link, style=STYLE_PRIMARY))
    if is_valid_url(admin_contact):
        links.append(btn("💋 Contact Admin", url=admin_contact, style=STYLE_DANGER))
    if links:
        rows.append(links)
    return rows


async def send_or_edit_help_page(_, message, page_number, edit=False):
    if page_number < 0 or page_number >= len(help_pages):
        return
    rows = await _help_keyboard(page_number)
    if edit:
        await edit_styled_message(
            message.chat.id,
            message.id,
            help_pages[page_number],
            rows=rows,
            parse_mode="HTML",
            pyro_message=message,
        )
    else:
        await send_styled_message(
            message.chat.id,
            help_pages[page_number],
            rows=rows,
            parse_mode="HTML",
            reply_to_message_id=message.id,
            pyro_message=message,
        )


@app.on_message(filters.command("id"))
async def id_cmd(_, message):
    chat = message.chat
    user = message.from_user
    thread_id = getattr(message, "message_thread_id", None)

    lines = [
        "🆔 <b>Tumhari IDs Ready Hain, Cutie~</b> ✨",
        "<i>┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄</i>",
    ]
    if user:
        lines.append(f"👤 <b>Your User ID:</b> <code>{user.id}</code>")
    chat_title = getattr(chat, "title", None)
    if chat_title:
        lines.append(f"💬 <b>Chat:</b> {html.escape(chat_title)}")
    lines.append(f"🆔 <b>Chat ID:</b> <code>{chat.id}</code>")

    if thread_id:
        lines.append(f"🧵 <b>Topic ID:</b> <code>{thread_id}</code>")
        lines.append(f"📌 <b>Set Chat ID Format:</b> <code>{chat.id}/{thread_id}</code>")

    reply = message.reply_to_message
    if reply:
        if reply.from_user:
            lines.append(f"↩️ <b>Replied User ID:</b> <code>{reply.from_user.id}</code>")
        fwd_chat = getattr(reply, "forward_from_chat", None)
        fwd_user = getattr(reply, "forward_from", None)
        fwd_origin = getattr(reply, "forward_origin", None)
        if not fwd_chat and fwd_origin is not None:
            fwd_chat = getattr(fwd_origin, "chat", None) or getattr(fwd_origin, "sender_chat", None)
        if not fwd_user and fwd_origin is not None:
            fwd_user = getattr(fwd_origin, "sender_user", None)
        if fwd_chat:
            fwd_title = getattr(fwd_chat, "title", None) or ""
            label = f" ({html.escape(fwd_title)})" if fwd_title else ""
            lines.append(f"📨 <b>Forwarded Chat ID:</b> <code>{fwd_chat.id}</code>{label}")
        elif fwd_user:
            lines.append(f"📨 <b>Forwarded User ID:</b> <code>{fwd_user.id}</code>")

    lines.append("\n<i>💡 Kisi channel/group ki message yahan forward karke reply mein /id bhejo uska Chat ID nikalne ke liye~</i>")
    await message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


@app.on_message(filters.command("help"))
async def help_cmd(client, message):
    if not message.from_user:
        return
    await send_or_edit_help_page(client, message, 0, edit=False)


@app.on_callback_query(filters.regex(r"^start_help$"))
async def help_button_callback(client, callback_query):
    if not callback_query.from_user or not callback_query.message:
        return
    await callback_query.answer("💌 Opening my secret guide~")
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
    rows = await _contact_buttons("💎 See Plans", "see_plan", primary_style=STYLE_SUCCESS)
    await send_styled_message(
        message.chat.id,
        TERMS_TEXT,
        rows=rows,
        parse_mode="HTML",
        reply_to_message_id=message.id,
        pyro_message=message,
    )


@app.on_message(filters.command("plan") & filters.private)
async def plan(client, message):
    rows = await _contact_buttons("📜 See Terms", "see_terms", primary_style=STYLE_PRIMARY)
    await send_styled_message(
        message.chat.id,
        await _plan_text(),
        rows=rows,
        parse_mode="HTML",
        reply_to_message_id=message.id,
        pyro_message=message,
    )


@app.on_callback_query(filters.regex(r"^see_plan$"))
async def see_plan(client, callback_query):
    rows = await _contact_buttons("📜 See Terms", "see_terms", primary_style=STYLE_PRIMARY)
    await edit_styled_message(
        callback_query.message.chat.id,
        callback_query.message.id,
        await _plan_text(),
        rows=rows,
        parse_mode="HTML",
        pyro_message=callback_query.message,
    )
    await callback_query.answer()


@app.on_callback_query(filters.regex(r"^see_terms$"))
async def see_terms(client, callback_query):
    rows = await _contact_buttons("💎 See Plans", "see_plan", primary_style=STYLE_SUCCESS)
    await edit_styled_message(
        callback_query.message.chat.id,
        callback_query.message.id,
        TERMS_TEXT,
        rows=rows,
        parse_mode="HTML",
        pyro_message=callback_query.message,
    )
    await callback_query.answer()
