# Copyright (c) 2025 Gagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

import io
import random
import aiohttp
from shared_client import client as bot_client, app
from telethon import events
from config import OWNER_ID, JOIN_LINK, ADMIN_CONTACT
from utils.func import (
    add_premium_user,
    is_private_chat,
    format_ist,
    START_CAPTION,
)

ANIME_SFW_CATEGORIES = ("neko", "waifu", "kitsune", "husbando")
ANIME_API_HEADERS = {"User-Agent": "SaveRestrictedContentBot/3.0"}


async def _fetch_random_sfw_anime_photo():
    category = random.choice(ANIME_SFW_CATEGORIES)
    api_url = f"https://nekos.best/api/v2/{category}"
    timeout = aiohttp.ClientTimeout(total=8)
    async with aiohttp.ClientSession(timeout=timeout, headers=ANIME_API_HEADERS) as session:
        async with session.get(api_url) as resp:
            if resp.status != 200:
                return None
            data = await resp.json()
            results = data.get("results") or []
            if not results or not results[0].get("url"):
                return None
            image_url = results[0]["url"]

        async with session.get(image_url) as img_resp:
            if img_resp.status != 200:
                return None
            img_bytes = await img_resp.read()
            if not img_bytes:
                return None
            ext = image_url.rsplit(".", 1)[-1].lower()
            if ext not in ("png", "jpg", "jpeg", "webp"):
                ext = "png"
            buf = io.BytesIO(img_bytes)
            buf.name = f"anime.{ext}"
            return buf
from pyrogram import filters
from pyrogram.types import InlineKeyboardButton as IK, InlineKeyboardMarkup as IKM
from plugins.start import subscribe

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
    return bool(url and url.startswith(("http://", "https://", "tg://")))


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

    try:
        photo = await _fetch_random_sfw_anime_photo()
        if photo is not None:
            await message.reply_photo(
                photo,
                caption=START_CAPTION,
                reply_markup=kb,
            )
            return
    except Exception as e:
        print(f"Could not fetch random SFW anime photo: {e}", flush=True)

    await message.reply_text(START_CAPTION, reply_markup=kb)