# Copyright (c) 2025 Gagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import asyncio
import io
import random
from collections import deque
from urllib.parse import urlparse

import aiohttp
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardButton as IK, InlineKeyboardMarkup as IKM
from telethon import events

from config import OWNER_ID, JOIN_LINK, ADMIN_CONTACT
from plugins.shortener import require_verified_or_prompt
from plugins.start import subscribe
from shared_client import client as bot_client, app
from utils.func import (
    add_premium_user,
    consume_verify_token,
    format_ist,
    get_shortener_config,
    is_premium_user,
    is_private_chat,
    START_CAPTION,
)
from utils.shortener import build_verification_prompt, format_hours_label

ANIME_SFW_CATEGORIES = ("neko", "waifu", "kitsune", "husbando")
ANIME_API_HEADERS = {"User-Agent": "SaveRestrictedContentBot/3.0"}
_ANIME_BATCH_SIZE = 20
_MAX_FILE_ID_CACHE = 50

_http_session: aiohttp.ClientSession | None = None
_anime_url_queue: deque[str] = deque()
_anime_file_id_cache: deque[str] = deque(maxlen=_MAX_FILE_ID_CACHE)
_refill_task: asyncio.Task | None = None

VALID_UNITS = {
    'min', 'mins', 'minute', 'minutes',
    'hour', 'hours',
    'day', 'days',
    'week', 'weeks',
    'month', 'months',
    'year', 'years',
    'decade', 'decades',
}


def _is_valid_url(url: str) -> bool:
    if not url or any(ch.isspace() for ch in url):
        return False
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https", "tg") and bool(parsed.netloc)


async def _get_http_session() -> aiohttp.ClientSession:
    global _http_session
    if _http_session is None or _http_session.closed:
        timeout = aiohttp.ClientTimeout(total=5)
        _http_session = aiohttp.ClientSession(timeout=timeout, headers=ANIME_API_HEADERS)
    return _http_session


async def _refill_anime_urls():
    try:
        category = random.choice(ANIME_SFW_CATEGORIES)
        api_url = f"https://nekos.best/api/v2/{category}?amount={_ANIME_BATCH_SIZE}"
        session = await _get_http_session()
        async with session.get(api_url) as resp:
            if resp.status != 200:
                return
            data = await resp.json()
            urls = [item["url"] for item in (data.get("results") or []) if item.get("url")]
            random.shuffle(urls)
            _anime_url_queue.extend(urls)
    except Exception as e:
        print(f"Could not refill random SFW anime URLs: {e}", flush=True)


def _schedule_refill():
    global _refill_task
    if len(_anime_url_queue) < 5 and (_refill_task is None or _refill_task.done()):
        _refill_task = asyncio.create_task(_refill_anime_urls())


async def _get_next_anime_url() -> str | None:
    if not _anime_url_queue:
        await _refill_anime_urls()
    if not _anime_url_queue:
        return None
    url = _anime_url_queue.popleft()
    _schedule_refill()
    return url


async def _download_anime_bytes(image_url: str):
    session = await _get_http_session()
    async with session.get(image_url) as img_resp:
        if img_resp.status != 200:
            return None
        img_bytes = await img_resp.read()
        if not img_bytes:
            return None
        ext = image_url.rsplit(".", 1)[-1].split("?", 1)[0].lower()
        if ext not in ("png", "jpg", "jpeg", "webp"):
            ext = "png"
        buf = io.BytesIO(img_bytes)
        buf.name = f"anime.{ext}"
        return buf


@bot_client.on(events.NewMessage(pattern=r'^/add(?:@\w+)?(?:\s|$)'))
async def add_premium_handler(event):
    if not await is_private_chat(event):
        await event.respond(
            'This command can only be used in private chats for security reasons.'
        )
        return
    user_id = event.sender_id
    if user_id not in OWNER_ID:
        await event.respond('This command is restricted to the bot owner.')
        return
    parts = (event.message.text or '').split()
    if len(parts) != 4:
        await event.respond(
            "Invalid format. Use: /add user_id duration_value duration_unit\n"
            "Example: /add 123456 1 week"
        )
        return
    try:
        target_user_id = int(parts[1])
        duration_value = int(parts[2])
        duration_unit = parts[3].lower()
        if duration_value <= 0:
            await event.respond('Duration value must be a positive integer.')
            return
        if duration_unit not in VALID_UNITS:
            await event.respond(
                "Invalid duration unit. Choose from: min, hours, days, weeks, month, year, decades"
            )
            return
        success, result = await add_premium_user(target_user_id, duration_value, duration_unit)
        if success:
            formatted_expiry = format_ist(result)
            await event.respond(
                f"✅ User {target_user_id} added as premium member\n"
                f"Subscription valid until: {formatted_expiry} (IST)"
            )
            try:
                await bot_client.send_message(
                    target_user_id,
                    f"✅ You have been added as a premium member\n"
                    f"**Validity up to**: {formatted_expiry} (IST)"
                )
            except Exception as notify_err:
                await event.respond(f"⚠️ Added in database, but could not notify user: {notify_err}")
        else:
            await event.respond(f'❌ Failed to add premium user: {result}')
    except ValueError:
        await event.respond('Invalid user ID or duration value. Both must be integers.')
    except Exception as e:
        await event.respond(f'Error: {str(e)}')


@app.on_message(filters.command("start"))
async def start_handler(client, message):
    if not message.from_user:
        return
    subscription_status = await subscribe(client, message)
    if subscription_status == 1:
        return

    rows = [[
        IK("🔑 Login", callback_data="start_login"),
        IK("❓ Help", callback_data="start_help"),
    ]]
    link_row = []
    if _is_valid_url(JOIN_LINK):
        link_row.append(IK("📢 Join Channel", url=JOIN_LINK))
    if _is_valid_url(ADMIN_CONTACT):
        link_row.append(IK("💬 Contact Admin", url=ADMIN_CONTACT))
    if link_row:
        rows.append(link_row)
    kb = IKM(rows)

    uid = message.from_user.id
    parts = (message.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) == 2 else ""

    if payload.startswith("verify_"):
        v_token = payload[len("verify_"):].strip()
        v_res = await consume_verify_token(uid, v_token)
        if v_res.get("ok"):
            hrs_lbl = format_hours_label(v_res.get("hours", 4.0))
            exp_lbl = format_ist(v_res.get("expires_at"))
            await message.reply_text(
                f"✅ **Verification Successful!**\n\n"
                f"⏳ **Access Granted For:** `{hrs_lbl}`\n"
                f"🕒 **Valid Till:** `{exp_lbl} IST`\n\n"
                f"{START_CAPTION}",
                reply_markup=kb,
            )
            return

        reason_map = {
            "already_used": "⚠️ <b>Yeh verification link pehle hi use ho chuka hai!</b> Naya link open karein:",
            "wrong_user": "🚫 <b>Yeh verification link kisi aur user ke liye generate hua tha!</b> Apna link open karein:",
            "expired_link": "⌛ <b>Verification link expire ho gaya tha!</b> Naya link open karein:",
            "invalid": "❌ <b>Invalid verification token!</b> Niche diye link se verify karein:",
        }
        notice = reason_map.get(v_res.get("reason"), reason_map["invalid"])
        if not await is_premium_user(uid):
            uname = message.from_user.first_name or "User"
            prompt_text, prompt_kb = await build_verification_prompt(
                client, uid, user_name=uname, extra_notice=notice
            )
            await message.reply_text(
                prompt_text,
                reply_markup=prompt_kb,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
            return

    cfg = await get_shortener_config()
    if cfg.get("enabled") and not await is_premium_user(uid):
        await require_verified_or_prompt(client, message)
        return

    # Fast path: once we have a pool of cached Telegram file_ids, serve immediately (~0.1s)
    if len(_anime_file_id_cache) >= 10:
        _schedule_refill()
        try:
            await message.reply_photo(
                random.choice(_anime_file_id_cache),
                caption=START_CAPTION,
                reply_markup=kb,
            )
            return
        except Exception:
            pass

    image_url = await _get_next_anime_url()
    if image_url:
        try:
            sent = await message.reply_photo(
                image_url,
                caption=START_CAPTION,
                reply_markup=kb,
            )
            if sent and getattr(sent, "photo", None):
                _anime_file_id_cache.append(sent.photo.file_id)
            return
        except Exception as url_err:
            print(f"Direct anime URL failed, falling back to bytes: {url_err}", flush=True)
            try:
                photo = await _download_anime_bytes(image_url)
                if photo is not None:
                    sent = await message.reply_photo(
                        photo,
                        caption=START_CAPTION,
                        reply_markup=kb,
                    )
                    if sent and getattr(sent, "photo", None):
                        _anime_file_id_cache.append(sent.photo.file_id)
                    return
            except Exception as byte_err:
                print(f"Anime bytes fallback failed: {byte_err}", flush=True)

    # Fallback to any cached file_id before plain text
    if _anime_file_id_cache:
        try:
            await message.reply_photo(
                random.choice(_anime_file_id_cache),
                caption=START_CAPTION,
                reply_markup=kb,
            )
            return
        except Exception:
            pass

    await message.reply_text(START_CAPTION, reply_markup=kb)


async def run_premium_plugin():
    asyncio.create_task(_refill_anime_urls())
