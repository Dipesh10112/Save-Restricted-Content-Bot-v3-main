# Growth, Security, Automation & Flirty Chat Plugin
# Includes: Force-Sub, /refer, /ban, /unban, /broadcast, Direct Link Auto-Detect, and Flirty Chat.

import asyncio
import html
import logging
import random
import re
import secrets
import time
from urllib.parse import quote_plus

from pyrogram import filters
from pyrogram.enums import ChatMemberStatus, ChatType, ParseMode
from pyrogram.errors import FloodWait, UserNotParticipant

from config import OWNER_ID
from shared_client import app
from utils.func import (
    E,
    ban_user,
    get_bot_settings,
    get_referral_stats,
    get_ui_config,
    is_user_banned,
    remember_user_profile,
    send_log_event,
    unban_user,
    users_collection,
)
from utils.shortener import (
    build_home_screen,
    format_hours_label,
    get_bot_username,
    is_valid_url,
)
from utils.ui import (
    STYLE_DANGER,
    STYLE_PRIMARY,
    STYLE_SUCCESS,
    btn,
    edit_styled_message,
    send_styled_message,
)

logger = logging.getLogger(__name__)

# {token: {"user_id": int, "url": str, "cid": str, "sid": int, "lt": str, "created_at": float}}
_pending_quick_tg: dict[str, dict] = {}
_QUICK_TG_TTL = 600
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)


def _prune_quick_tg():
    now = time.monotonic()
    stale = [k for k, v in _pending_quick_tg.items() if (now - v.get("created_at", 0)) > _QUICK_TG_TTL]
    for k in stale:
        _pending_quick_tg.pop(k, None)


async def check_ban_and_notify(user_id: int, *, chat_id: int | None = None, pyro_message=None, telethon_event=None) -> bool:
    """Return True if user is allowed (not banned); False if banned."""
    if not await is_user_banned(user_id):
        return True
    msg_html = (
        "💔 <b>Access Restricted</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "<blockquote>Admin ne tumhara access ban kar diya hai. Agar galti lagti hai toh Admin se contact karein.</blockquote>"
    )
    if pyro_message is not None:
        await send_styled_message(
            pyro_message.chat.id, msg_html, parse_mode="HTML", reply_to_message_id=pyro_message.id, pyro_message=pyro_message
        )
    elif telethon_event is not None:
        await telethon_event.reply(msg_html, parse_mode="html")
    elif chat_id is not None:
        await send_styled_message(chat_id, msg_html, parse_mode="HTML", pyro_client=app)
    return False


async def _is_member_of_force_sub(pyro_client, user_id: int, channel_ref: str) -> tuple[bool, bool]:
    """Return (is_joined, check_succeeded)."""
    try:
        target = int(channel_ref) if re.match(r"^-?\d+$", channel_ref) else channel_ref
        member = await pyro_client.get_chat_member(target, int(user_id))
        status = getattr(member, "status", None)
        joined = status in {
            ChatMemberStatus.MEMBER,
            ChatMemberStatus.ADMINISTRATOR,
            ChatMemberStatus.OWNER,
            ChatMemberStatus.RESTRICTED,
        }
        return joined, True
    except UserNotParticipant:
        return False, True
    except Exception as e:
        logger.warning(f"Force-sub membership check skipped ({channel_ref}): {e}")
        return True, False


async def check_force_sub_or_prompt(
    pyro_client,
    user_id: int,
    *,
    chat_id: int,
    reply_to_message_id: int | None = None,
    pyro_message=None,
    telethon_event=None,
) -> bool:
    """Return True if user passes Force-Sub (or disabled/owner); otherwise send Join prompt and return False."""
    uid = int(user_id)
    if uid in OWNER_ID:
        return True
    settings = await get_bot_settings()
    if not settings.get("force_sub_enabled"):
        return True
    channel_ref = str(settings.get("force_sub_channel") or "").strip()
    if not channel_ref:
        return True

    joined, ok = await _is_member_of_force_sub(pyro_client, uid, channel_ref)
    if not ok or joined:
        return True

    join_url = settings.get("join_link") or ""
    if not is_valid_url(join_url) and channel_ref.startswith("@"):
        join_url = f"https://t.me/{channel_ref.lstrip('@')}"

    rows = []
    if is_valid_url(join_url):
        rows.append([btn("📢 Join Channel", url=join_url, style=STYLE_PRIMARY)])
    rows.append([btn("🔄 I Joined — Verify 💋", callback_data="fsub_check", style=STYLE_SUCCESS)])

    text = (
        "🔒 <b>Pehle Mere Channel Pe Aa Jao, Cutie~</b> 💋\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "<blockquote>"
        "✨ Mujhse baatein karne aur downloads start karne ke liye pehle niche channel join karo na~\n"
        "Join karne ke baad <b>I Joined — Verify</b> dabao, main yahin wait kar rahi hoon 😘"
        "</blockquote>"
    )
    await send_styled_message(
        chat_id,
        text,
        rows=rows,
        parse_mode="HTML",
        reply_to_message_id=reply_to_message_id,
        pyro_message=pyro_message,
        pyro_client=pyro_client,
        telethon_event=telethon_event,
    )
    return False


@app.on_callback_query(filters.regex(r"^fsub_check$"))
async def force_sub_verify_callback(pyro_client, query):
    if not query.from_user or not query.message:
        return
    uid = query.from_user.id
    if await is_user_banned(uid):
        await query.answer("💔 Your access is restricted.", show_alert=True)
        return
    settings = await get_bot_settings()
    channel_ref = str(settings.get("force_sub_channel") or "").strip()
    if settings.get("force_sub_enabled") and channel_ref:
        joined, ok = await _is_member_of_force_sub(pyro_client, uid, channel_ref)
        if ok and not joined:
            await query.answer("🙈 Abhi join nahi kiya cutie! Pehle channel join karo fir tap karo~", show_alert=True)
            return

    await query.answer("💋 Thank you jaan! Ab sab unlocked hai~")
    uname = query.from_user.first_name or "Cutie"
    home_text, home_rows = await build_home_screen(uid, user_name=uname)
    await edit_styled_message(
        query.message.chat.id,
        query.message.id,
        home_text,
        rows=home_rows,
        parse_mode="HTML",
        pyro_message=query.message,
    )


async def _build_refer_view(pyro_client, uid: int) -> tuple[str, list[list[dict]]]:
    stats = await get_referral_stats(uid)
    bot_uname = await get_bot_username(pyro_client)
    ref_link = f"https://t.me/{bot_uname}?start=ref_{uid}" if bot_uname else f"/start ref_{uid}"
    target = stats["target"]
    count = stats["count"]
    hrs_lbl = format_hours_label(stats["reward_hours"])
    rem = target - (count % target) if (count % target) != 0 or count == 0 else target
    status_line = "🟢 Active" if stats["enabled"] else "🔴 Paused by Admin"

    text = (
        f"🎁 <b>Invite Friends &amp; Unlock Free VIP, Jaan~</b> 💋\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<blockquote>"
        f"📡 <b>Program:</b> {status_line}\n"
        f"👥 <b>Tumhare Invites:</b> <code>{count}</code>\n"
        f"🎯 <b>Milestone:</b> Har <code>{target}</code> naye friends → <code>{hrs_lbl}</code> free access!\n"
        f"⏳ <b>Agle Reward Ke Liye Baaki:</b> <code>{rem}</code> invite(s)\n\n"
        f"🔗 <b>Tumhara Personal Invite Link:</b>\n<code>{html.escape(ref_link)}</code>"
        f"</blockquote>\n\n"
        f"<i>Apne friends ko bhejo aur bina kuch kiye mera VIP saath pao 😘</i>"
    )
    rows = []
    if bot_uname:
        share_text = quote_plus("💋 Is flirty & super-fast Telegram downloader bot ko try karo — HD YT/Insta & restricted content dono milta hai!")
        share_url = f"https://t.me/share/url?url={quote_plus(ref_link)}&text={share_text}"
        rows.append([btn("💌 Share Invite Link", url=share_url, style=STYLE_SUCCESS)])
    rows.append([btn("🔙 Back", callback_data="start_home", style=STYLE_PRIMARY)])
    return text, rows


@app.on_message(filters.command("refer") & filters.private)
async def refer_command(pyro_client, message):
    if not message.from_user:
        return
    uid = message.from_user.id
    if not await check_ban_and_notify(uid, pyro_message=message):
        return
    text, rows = await _build_refer_view(pyro_client, uid)
    await send_styled_message(
        message.chat.id, text, rows=rows, parse_mode="HTML", reply_to_message_id=message.id, pyro_message=message
    )


@app.on_callback_query(filters.regex(r"^start_refer$"))
async def refer_button_callback(pyro_client, query):
    if not query.from_user or not query.message:
        return
    uid = query.from_user.id
    if await is_user_banned(uid):
        await query.answer("💔 Your access is restricted.", show_alert=True)
        return
    await query.answer("🎁 Opening Refer & Earn~")
    text, rows = await _build_refer_view(pyro_client, uid)
    msg = query.message
    if getattr(msg, "media", None) or getattr(msg, "photo", None):
        await send_styled_message(
            msg.chat.id, text, rows=rows, parse_mode="HTML", reply_to_message_id=msg.id, pyro_client=pyro_client
        )
        return
    await edit_styled_message(msg.chat.id, msg.id, text, rows=rows, parse_mode="HTML", pyro_message=msg)


@app.on_message(filters.command("ban") & filters.private)
async def ban_command(pyro_client, message):
    if not message.from_user or message.from_user.id not in OWNER_ID:
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 2 or not parts[1].lstrip("-").isdigit():
        await message.reply_text(
            "✨ <b>Usage:</b> <code>/ban user_id [reason]</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    target_uid = int(parts[1])
    reason = parts[2].strip() if len(parts) >= 3 else ""
    if target_uid in OWNER_ID:
        await message.reply_text("😉 Boss, owner ko ban nahi kar sakte!")
        return
    await ban_user(target_uid, reason=reason)
    try:
        from plugins.batch import request_batch_cancel
        await request_batch_cancel(target_uid)
    except Exception:
        pass
    await message.reply_text(
        f"🚫 <b>User Banned:</b> <code>{target_uid}</code>"
        + (f"\n📝 <b>Reason:</b> <code>{html.escape(reason)}</code>" if reason else ""),
        parse_mode=ParseMode.HTML,
    )
    try:
        await pyro_client.send_message(
            target_uid,
            "💔 <b>Access Restricted</b>\nAdmin ne tumhara bot access ban kar diya hai."
            + (f"\n📝 <b>Reason:</b> <code>{html.escape(reason)}</code>" if reason else ""),
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass
    asyncio.create_task(
        send_log_event(
            pyro_client,
            f"🚫 <b>User Banned</b>\n👤 <code>{target_uid}</code>\n👑 By: <code>{message.from_user.id}</code>"
            + (f"\n📝 Reason: <code>{html.escape(reason)}</code>" if reason else ""),
        )
    )


@app.on_message(filters.command("unban") & filters.private)
async def unban_command(pyro_client, message):
    if not message.from_user or message.from_user.id not in OWNER_ID:
        return
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip().lstrip("-").isdigit():
        await message.reply_text("✨ <b>Usage:</b> <code>/unban user_id</code>", parse_mode=ParseMode.HTML)
        return
    target_uid = int(parts[1].strip())
    await unban_user(target_uid)
    await message.reply_text(f"💖 <b>User Unbanned:</b> <code>{target_uid}</code>", parse_mode=ParseMode.HTML)
    try:
        await pyro_client.send_message(
            target_uid,
            "💋 <b>Good News Cutie~</b> Admin ne tumhe unban kar diya hai! Ab <code>/start</code> dabao 😘",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass
    asyncio.create_task(
        send_log_event(pyro_client, f"💖 <b>User Unbanned</b>\n👤 <code>{target_uid}</code>")
    )


@app.on_message(filters.command("broadcast") & filters.private)
async def broadcast_command(pyro_client, message):
    if not message.from_user or message.from_user.id not in OWNER_ID:
        return
    if not message.reply_to_message:
        await message.reply_text(
            "📡 <b>Broadcast karne ke liye kisi message ko reply karke <code>/broadcast</code> bhejein</b>\n"
            "<i>(Auto-pin ke liye <code>/broadcast -pin</code> use karein)</i>",
            parse_mode=ParseMode.HTML,
        )
        return

    pin_msg = "-pin" in (message.text or "").lower()
    src_msg = message.reply_to_message
    user_ids = [
        int(doc["user_id"])
        async for doc in users_collection.find({"is_banned": {"$ne": True}}, {"user_id": 1})
        if doc.get("user_id")
    ]
    total = len(user_ids)
    if total == 0:
        await message.reply_text("🙈 Database mein abhi koi users nahi hain!")
        return

    status = await message.reply_text(
        f"📡 <b>Broadcasting to <code>{total}</code> users…</b>",
        parse_mode=ParseMode.HTML,
    )
    sent = 0
    failed = 0
    for idx, uid in enumerate(user_ids, 1):
        try:
            copied = await src_msg.copy(uid)
            if pin_msg and copied:
                try:
                    await copied.pin(both_sides=True, disable_notification=True)
                except Exception:
                    pass
            sent += 1
        except FloodWait as fw:
            await asyncio.sleep(min(60, int(getattr(fw, "value", 1) or 1)) + 0.5)
            try:
                copied = await src_msg.copy(uid)
                if pin_msg and copied:
                    try:
                        await copied.pin(both_sides=True, disable_notification=True)
                    except Exception:
                        pass
                sent += 1
            except Exception:
                failed += 1
        except Exception:
            failed += 1

        if idx % 25 == 0 or idx == total:
            try:
                await status.edit_text(
                    f"📡 <b>Broadcasting…</b>\n"
                    f"📊 Progress: <code>{idx}/{total}</code>\n"
                    f"✅ Sent: <code>{sent}</code>  •  ❌ Failed: <code>{failed}</code>",
                    parse_mode=ParseMode.HTML,
                )
            except Exception:
                pass
        await asyncio.sleep(0.04)

    await status.edit_text(
        f"💋 <b>Broadcast Complete, Boss!</b> ✨\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"👥 <b>Total:</b> <code>{total}</code>\n"
        f"✅ <b>Delivered:</b> <code>{sent}</code>\n"
        f"❌ <b>Failed/Blocked:</b> <code>{failed}</code>",
        parse_mode=ParseMode.HTML,
    )


def _pick_flirty_chat_reply(text: str, user_name: str = "Cutie") -> str:
    low = (text or "").lower().strip()
    safe_name = html.escape(user_name or "Cutie")
    if re.search(r"\b(hi+|hello|hey+|hlo+|namaste|hii+)\b", low):
        return random.choice([
            f"💋 Hey {safe_name}~ aaj badi yaad aa rahi hai meri? 😉 Koi link bhejo ya bas baatein karni hai?",
            f"🌸 Hii handsome! Main toh kab se online hoon sirf tumhare liye~ Bolo kya help karun? 😘",
            f"✨ Hello {safe_name}! Tum aaye toh chat mein jaan aa gayi~ Koi video ya channel link do na 💌",
        ])
    if any(w in low for w in ("love", "pyar", "pyaar", "kiss", "jaan", "baby", "cute", "hot", "beautiful", "gorgeous", "handsome")):
        return random.choice([
            f"🙈 Uff {safe_name}, itna pyaar? Sharma jaungi main~ 💋 Ab bolo kaunsa secret video nikaalna hai?",
            f"😘 Mmm~ sweet toh tum bhi kam nahi ho, jaan! Koi link bhejo, abhi turant laa ke doongi ✨",
            f"💖 Aww baby! Tumhari baatein dil jeet leti hain~ /dl ya koi link try karo na 🌸",
        ])
    if any(w in low for w in ("miss", "yaad")):
        return f"🥺 Main bhi tumhe miss kar rahi thi, {safe_name}! Chalo ab /start ya koi link bhej ke time bitayein saath mein 💋"
    if any(w in low for w in ("bore", "bored", "sad", "akela", "lonely", "tired")):
        return f"🌸 Aww cutie, bore ho rahe ho? Koi mast YT/Insta reel ya movie link bhejo na — abhi mood fresh kar deti hoon 😘✨"
    if any(w in low for w in ("gm", "good morning", "subah")):
        return f"☀️ Good morning, {safe_name}! Subah-subah meri yaad aa gayi? Have a lovely day jaan~ 💋"
    if any(w in low for w in ("gn", "good night", "raat", "so ja")):
        return f"🌙 Good night, {safe_name}~ Sweet dreams… sapno mein bhi aa jaungi main 😉💋"
    if any(w in low for w in ("thank", "thx", "shukriya", "dhanyavad", "tx")):
        return f"💋 Arre {safe_name}, apno ko thank you nahi bolte~ Bas ek pyaari smile kaafi hai 😘"
    if any(w in low for w in ("kya kar", "kaise ho", "kaisi ho", "how are you", "wyd")):
        return f"😉 Bas tumhara hi intezaar kar rahi thi, {safe_name}! Koi Telegram ya YT/Insta link bhejo, saath mein kaam karte hain ✨"
    return random.choice([
        f"😘 Ooh {safe_name}, baatein toh badi cute karte ho~ Agar koi post ya video chahiye toh seedha link bhej do na 💋",
        f"🌸 Suno jaan~ seedha Telegram post link ya YouTube/Insta URL bhej do, ya <code>/help</code> dabao ✨",
        f"😉 Main samajh rahi hoon sab, cutie! Bas ek link bhejo aur mera jaadu dekho 💌",
    ])


@app.on_callback_query(filters.regex(r"^quick_tg:"))
async def quick_tg_callback(pyro_client, query):
    if not query.from_user or not query.message:
        return
    parts = str(query.data or "").split(":", 2)
    if len(parts) != 3:
        await query.answer("❌ Invalid action", show_alert=True)
        return
    _, token, action = parts
    uid = query.from_user.id
    remember_user_profile(query.from_user)

    _prune_quick_tg()
    entry = _pending_quick_tg.get(token)
    if not entry:
        await query.answer("⌛ Yeh menu expire ho gaya, cutie! Link dubara bhejo~", show_alert=True)
        return
    if int(entry["user_id"]) != uid:
        await query.answer("🙈 Cutie, yeh tumhara link nahi hai~", show_alert=True)
        return

    if action == "cancel":
        _pending_quick_tg.pop(token, None)
        await query.answer("🌸 Cancelled!")
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            "🌸 <b>Thik hai jaan, cancel kar diya~</b> Koi aur link bhejna ho toh main yahin hoon 😘",
            rows=None,
            parse_mode="HTML",
            pyro_message=query.message,
        )
        return

    _pending_quick_tg.pop(token, None)
    await query.answer("💋 Shuru kar rahi hoon, cutie~")
    if action == "single":
        from plugins.batch import run_single_link
        await run_single_link(pyro_client, query.message, uid, entry["url"], edit_target=query.message)
    elif action == "batch":
        from plugins.batch import start_batch_from_link
        await start_batch_from_link(pyro_client, query.message, uid, entry["cid"], entry["sid"], entry["lt"], edit_target=query.message)


@app.on_message(filters.text & filters.private, group=5)
async def smart_link_and_flirt_router(pyro_client, message):
    if not message.from_user or not message.text:
        return
    text = message.text.strip()
    if not text or text.startswith("/"):
        return

    uid = message.from_user.id
    remember_user_profile(message.from_user)
    # Skip if any active interactive state is waiting for user input
    from utils.custom_filters import get_user_step
    if get_user_step(uid):
        return
    try:
        from plugins.batch import Z as batch_Z
        if uid in batch_Z:
            return
    except Exception:
        pass
    try:
        from plugins.settings import active_conversations as set_convs
        if uid in set_convs:
            return
    except Exception:
        pass
    try:
        from plugins.shortener import _admin_input_state as adm_state
        if uid in adm_state:
            return
    except Exception:
        pass
    try:
        from plugins.ui_editor import _ui_editor_state as ui_state
        if uid in ui_state:
            return
    except Exception:
        pass

    if not await check_ban_and_notify(uid, pyro_message=message):
        return

    # 1) Direct Telegram post link
    first_tok = text.split()[0]
    cid, sid, lt = E(first_tok)
    if cid and sid:
        if not await check_force_sub_or_prompt(
            pyro_client, uid, chat_id=message.chat.id, reply_to_message_id=message.id, pyro_message=message
        ):
            return
        _prune_quick_tg()
        token = secrets.token_hex(6)
        _pending_quick_tg[token] = {
            "user_id": uid,
            "url": first_tok,
            "cid": cid,
            "sid": sid,
            "lt": lt,
            "created_at": time.monotonic(),
        }
        rows = [
            [
                btn("⚡ Extract This Post", callback_data=f"quick_tg:{token}:single", style=STYLE_SUCCESS),
                btn("📦 Batch From Here", callback_data=f"quick_tg:{token}:batch", style=STYLE_PRIMARY),
            ],
            [btn("❌ Cancel", callback_data=f"quick_tg:{token}:cancel", style=STYLE_DANGER)],
        ]
        await send_styled_message(
            message.chat.id,
            "💋 <b>Telegram Link Mil Gaya, Cutie~</b> ✨\n"
            "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            "<blockquote>Bolo jaan, sirf yeh ek post chahiye ya yahin se poora batch shuru karun? 😉</blockquote>",
            rows=rows,
            parse_mode="HTML",
            reply_to_message_id=message.id,
            pyro_message=message,
        )
        return

    # 2) Direct HTTP(S) media link (YouTube, Instagram, FB, X, TikTok, etc.)
    url_match = _URL_IN_TEXT_RE.search(text)
    if url_match and "t.me/" not in url_match.group(0).lower() and "telegram.me/" not in url_match.group(0).lower():
        if not await check_force_sub_or_prompt(
            pyro_client, uid, chat_id=message.chat.id, reply_to_message_id=message.id, pyro_message=message
        ):
            return
        from plugins.ytdl import check_ytdl_pyro_access, probe_and_send_quality_picker
        if not await check_ytdl_pyro_access(pyro_client, message):
            return
        await probe_and_send_quality_picker(
            pyro_client, message.chat.id, uid, message.id, url_match.group(0), pyro_message=message
        )
        return

    # 3) Casual flirty girl chat reply
    ui_cfg = await get_ui_config()
    uname = message.from_user.first_name or "Cutie"
    if ui_cfg.get("flirt_mode", True):
        reply_html = _pick_flirty_chat_reply(text, user_name=uname)
    else:
        reply_html = (
            f"👋 Hey <b>{html.escape(uname)}</b>! Send a Telegram post link, a YT/Insta video URL, or use <code>/help</code>."
        )
    await message.reply_text(reply_html, parse_mode=ParseMode.HTML, disable_web_page_preview=True)
