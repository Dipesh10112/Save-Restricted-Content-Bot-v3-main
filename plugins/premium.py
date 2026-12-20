# Copyright (c) 2025 Gagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import asyncio
import io
import random
from urllib.parse import urlparse

import aiohttp
from PIL import Image
from pyrogram import filters
from pyrogram.enums import ParseMode
from pyrogram.types import InlineKeyboardButton as IK, InlineKeyboardMarkup as IKM
from telethon import events

from config import OWNER_ID
from shared_client import client as bot_client, app
from utils.func import (
    add_premium_user,
    consume_verify_token,
    format_ist,
    get_bot_settings,
    get_shortener_config,
    has_bot_access,
    is_private_chat,
    start_photos_collection,
    START_CAPTION,
)
from utils.shortener import build_generate_key_prompt, format_hours_label, is_valid_url

ANIME_SFW_CATEGORIES = ("neko", "waifu", "kitsune", "husbando")
ANIME_API_HEADERS = {"User-Agent": "SaveRestrictedContentBot/3.0"}
START_PHOTO_LIMIT = 20

# In-memory lightweight index: [{"slot": int, "file_id": str, "ext": str}]
_photo_pool: list[dict] = []
_last_photo_slot: int | None = None
_seed_task: asyncio.Task | None = None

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


def _compress_to_jpeg(raw_bytes: bytes) -> tuple[bytes, str]:
    """Resize/compress image bytes to compact JPEG (~150-300 KB) for MongoDB storage."""
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGB")
            elif img.mode != "RGB":
                img = img.convert("RGB")
            img.thumbnail((1024, 1024))
            out = io.BytesIO()
            img.save(out, format="JPEG", quality=80, optimize=True)
            return out.getvalue(), "jpg"
    except Exception:
        return raw_bytes, "png"


async def _load_photo_pool_from_db():
    global _photo_pool
    docs = await start_photos_collection.find(
        {}, {"_id": 0, "slot": 1, "file_id": 1, "ext": 1}
    ).sort("slot", 1).to_list(length=START_PHOTO_LIMIT)
    _photo_pool = [
        {"slot": int(d["slot"]), "file_id": d.get("file_id") or "", "ext": d.get("ext") or "jpg"}
        for d in docs
    ]


async def _seed_start_photos():
    """Download & store exactly 20 SFW anime photos in MongoDB once, then never call API again."""
    try:
        await _load_photo_pool_from_db()
        if len(_photo_pool) >= START_PHOTO_LIMIT:
            print(f"Start photos loaded from DB: {len(_photo_pool)}/{START_PHOTO_LIMIT}", flush=True)
            return

        existing_docs = await start_photos_collection.find(
            {}, {"_id": 0, "slot": 1, "source_url": 1}
        ).to_list(length=START_PHOTO_LIMIT)
        used_slots = {int(d["slot"]) for d in existing_docs}
        seen_urls = {d.get("source_url") for d in existing_docs if d.get("source_url")}
        missing_slots = [s for s in range(START_PHOTO_LIMIT) if s not in used_slots]
        if not missing_slots:
            return

        print(f"Seeding {len(missing_slots)} start photos into MongoDB...", flush=True)
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout, headers=ANIME_API_HEADERS) as session:
            candidate_urls: list[str] = []
            attempts = 0
            while missing_slots and attempts < 8:
                attempts += 1
                if not candidate_urls:
                    cat = random.choice(ANIME_SFW_CATEGORIES)
                    api_url = f"https://nekos.best/api/v2/{cat}?amount=20"
                    try:
                        async with session.get(api_url) as resp:
                            if resp.status == 200:
                                data = await resp.json()
                                for item in data.get("results") or []:
                                    u = item.get("url")
                                    if u and u not in seen_urls:
                                        candidate_urls.append(u)
                    except Exception as e:
                        print(f"Error fetching anime photo batch: {e}", flush=True)
                        await asyncio.sleep(1)
                        continue

                while missing_slots and candidate_urls:
                    img_url = candidate_urls.pop(0)
                    if img_url in seen_urls:
                        continue
                    try:
                        async with session.get(img_url) as img_resp:
                            if img_resp.status != 200:
                                continue
                            raw_bytes = await img_resp.read()
                            if not raw_bytes:
                                continue
                        compressed, ext = await asyncio.to_thread(_compress_to_jpeg, raw_bytes)
                        if len(compressed) > 5 * 1024 * 1024:
                            continue
                        slot = missing_slots.pop(0)
                        await start_photos_collection.update_one(
                            {"slot": slot},
                            {
                                "$set": {
                                    "slot": slot,
                                    "source_url": img_url,
                                    "ext": ext,
                                    "image_bytes": compressed,
                                    "file_id": "",
                                }
                            },
                            upsert=True,
                        )
                        seen_urls.add(img_url)
                        _photo_pool.append({"slot": slot, "file_id": "", "ext": ext})
                    except Exception as e:
                        print(f"Failed saving start photo slot: {e}", flush=True)

        await _load_photo_pool_from_db()
        print(f"Start photos seeded in DB: {len(_photo_pool)}/{START_PHOTO_LIMIT}", flush=True)
    except Exception as e:
        print(f"Start photo seeding error: {e}", flush=True)


def _pick_random_photo() -> dict | None:
    global _last_photo_slot
    if not _photo_pool:
        return None
    choices = _photo_pool
    if len(_photo_pool) > 1 and _last_photo_slot is not None:
        filtered = [p for p in _photo_pool if p["slot"] != _last_photo_slot]
        if filtered:
            choices = filtered
    picked = random.choice(choices)
    _last_photo_slot = picked["slot"]
    return picked


async def _send_start_photo(message, kb):
    if not _photo_pool:
        await _load_photo_pool_from_db()
    picked = _pick_random_photo()
    if not picked:
        return False

    slot = picked["slot"]
    file_id = picked.get("file_id") or ""
    if file_id:
        try:
            await message.reply_photo(file_id, caption=START_CAPTION, reply_markup=kb)
            return True
        except Exception as e:
            print(f"Cached start photo file_id failed (slot {slot}), re-uploading from DB: {e}", flush=True)

    # First-time upload or refreshed bot token: read bytes from MongoDB and cache file_id
    doc = await start_photos_collection.find_one({"slot": slot}, {"image_bytes": 1, "ext": 1})
    if not doc or not doc.get("image_bytes"):
        return False

    buf = io.BytesIO(bytes(doc["image_bytes"]))
    buf.name = f"start_{slot}.{doc.get('ext') or 'jpg'}"
    sent = await message.reply_photo(buf, caption=START_CAPTION, reply_markup=kb)
    if sent and getattr(sent, "photo", None):
        new_fid = sent.photo.file_id
        picked["file_id"] = new_fid
        await start_photos_collection.update_one(
            {"slot": slot}, {"$set": {"file_id": new_fid}}
        )
    return True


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

    uid = message.from_user.id
    settings = await get_bot_settings()
    join_link = settings.get("join_link", "")
    admin_contact = settings.get("admin_contact", "")

    rows = [[
        IK("🔑 Login", callback_data="start_login"),
        IK("❓ Help", callback_data="start_help"),
    ]]
    link_row = []
    if is_valid_url(join_link):
        link_row.append(IK("📢 Join Channel", url=join_link))
    if is_valid_url(admin_contact):
        link_row.append(IK("💬 Contact Admin", url=admin_contact))
    if link_row:
        rows.append(link_row)
    if uid in OWNER_ID:
        rows.append([IK("⚙️ Admin Settings", callback_data="admin_cb:open")])
    kb = IKM(rows)
    parts = (message.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) == 2 else ""

    has_access = await has_bot_access(uid)
    if payload.startswith("verify_"):
        v_token = payload[len("verify_"):].strip()
        v_res = await consume_verify_token(uid, v_token)
        if v_res.get("ok"):
            hrs_lbl = format_hours_label(v_res.get("hours", 4.0))
            exp_lbl = format_ist(v_res.get("expires_at"))
            tier = v_res.get("tier", "freemium")
            limit_val = (
                settings.get("premium_limit", 500)
                if tier == "premium"
                else settings.get("freemium_limit", 0)
            )
            tier_label = "Premium" if tier == "premium" else "Freemium"
            await message.reply_text(
                f"✅ **Verification Successful!**\n\n"
                f"🎫 **Tier:** `{tier_label}`\n"
                f"📥 **Batch Limit:** `{limit_val}`\n"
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
        if not has_access:
            uname = message.from_user.first_name or "User"
            prompt_text, prompt_kb = await build_generate_key_prompt(
                uid, user_name=uname, extra_notice=notice
            )
            await message.reply_text(
                prompt_text,
                reply_markup=prompt_kb,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
            return

    if not has_access:
        cfg = await get_shortener_config()
        if cfg.get("enabled"):
            uname = message.from_user.first_name or "User"
            prompt_text, prompt_kb = await build_generate_key_prompt(uid, user_name=uname)
            await message.reply_text(
                prompt_text,
                reply_markup=prompt_kb,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
            )
            return

    try:
        sent = await _send_start_photo(message, kb)
        if sent:
            return
    except Exception as e:
        print(f"Could not send DB start photo: {e}", flush=True)

    await message.reply_text(START_CAPTION, reply_markup=kb)


async def run_premium_plugin():
    global _seed_task
    _seed_task = asyncio.create_task(_seed_start_photos())
