# Copyright (c) 2025 Gagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import asyncio
import html
import io
import random
from urllib.parse import urlparse

import aiohttp
from PIL import Image
from pyrogram import filters
from pyrogram.enums import ParseMode
from telethon import events

from config import OWNER_ID
from shared_client import client as bot_client, app
from plugins.growth import check_ban_and_notify, check_force_sub_or_prompt
from utils.func import (
    add_premium_user,
    build_start_caption,
    consume_verify_token,
    format_ist,
    get_bot_settings,
    get_shortener_config,
    get_ui_config,
    has_bot_access,
    is_private_chat,
    register_user_visit,
    send_log_event,
    start_photos_collection,
    update_ui_config,
)
from utils.shortener import (
    build_generate_key_prompt,
    build_home_rows,
    build_home_screen,
    format_hours_label,
    is_valid_url,
)
from utils.ui import (
    STYLE_DANGER,
    STYLE_PRIMARY,
    STYLE_SUCCESS,
    btn,
    edit_styled_message,
    send_styled_message,
    send_styled_photo,
    to_pyrogram_markup,
)

ANIME_SFW_CATEGORIES = ("neko", "waifu", "kitsune", "husbando")
ANIME_API_HEADERS = {"User-Agent": "SaveRestrictedContentBot/3.0"}
START_PHOTO_LIMIT = 20

# In-memory lightweight index: [{"slot": int, "file_id": str, "botapi_file_id": str, "ext": str}]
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
        {"slot": {"$gte": 0}},
        {"_id": 0, "slot": 1, "file_id": 1, "botapi_file_id": 1, "ext": 1},
    ).sort("slot", 1).to_list(length=START_PHOTO_LIMIT)
    _photo_pool = [
        {
            "slot": int(d["slot"]),
            "file_id": d.get("file_id") or "",
            "botapi_file_id": d.get("botapi_file_id") or "",
            "ext": d.get("ext") or "jpg",
        }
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
            {"slot": {"$gte": 0}}, {"_id": 0, "slot": 1, "source_url": 1}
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
                                    "botapi_file_id": "",
                                }
                            },
                            upsert=True,
                        )
                        seen_urls.add(img_url)
                        _photo_pool.append({"slot": slot, "file_id": "", "botapi_file_id": "", "ext": ext})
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


async def _send_random_start_photo(
    chat_id: int,
    caption: str,
    rows: list[list[dict]],
    *,
    reply_to_message_id: int | None = None,
    pyro_message=None,
) -> bool:
    if not _photo_pool:
        await _load_photo_pool_from_db()
    picked = _pick_random_photo()
    if not picked:
        return False

    slot = picked["slot"]
    botapi_fid = picked.get("botapi_file_id") or ""
    if botapi_fid:
        ok, _ = await send_styled_photo(
            chat_id,
            photo_file_id=botapi_fid,
            caption=caption,
            rows=rows,
            parse_mode="HTML",
            reply_to_message_id=reply_to_message_id,
        )
        if ok:
            return True
        print(f"Cached Bot API start photo failed (slot {slot}), re-uploading from DB", flush=True)

    doc = await start_photos_collection.find_one({"slot": slot}, {"image_bytes": 1, "ext": 1})
    if doc and doc.get("image_bytes"):
        ext = doc.get("ext") or "jpg"
        ok, new_fid = await send_styled_photo(
            chat_id,
            photo_bytes=bytes(doc["image_bytes"]),
            filename=f"start_{slot}.{ext}",
            caption=caption,
            rows=rows,
            parse_mode="HTML",
            reply_to_message_id=reply_to_message_id,
        )
        if ok:
            if new_fid:
                picked["botapi_file_id"] = new_fid
                await start_photos_collection.update_one(
                    {"slot": slot}, {"$set": {"botapi_file_id": new_fid}}
                )
            return True

    # Pyrogram fallback
    kb = to_pyrogram_markup(rows)
    file_id = picked.get("file_id") or ""
    if file_id:
        try:
            if pyro_message is not None:
                await pyro_message.reply_photo(
                    file_id, caption=caption, reply_markup=kb, parse_mode=ParseMode.HTML, quote=True
                )
            else:
                await app.send_photo(
                    chat_id, file_id, caption=caption, reply_markup=kb, parse_mode=ParseMode.HTML
                )
            return True
        except Exception as e:
            print(f"Cached Pyrogram start photo failed (slot {slot}), re-uploading: {e}", flush=True)

    if not doc or not doc.get("image_bytes"):
        return False

    buf = io.BytesIO(bytes(doc["image_bytes"]))
    buf.name = f"start_{slot}.{doc.get('ext') or 'jpg'}"
    if pyro_message is not None:
        sent = await pyro_message.reply_photo(
            buf, caption=caption, reply_markup=kb, parse_mode=ParseMode.HTML, quote=True
        )
    else:
        sent = await app.send_photo(
            chat_id, buf, caption=caption, reply_markup=kb, parse_mode=ParseMode.HTML
        )
    if sent and getattr(sent, "photo", None):
        new_fid = sent.photo.file_id
        picked["file_id"] = new_fid
        await start_photos_collection.update_one(
            {"slot": slot}, {"$set": {"file_id": new_fid}}
        )
    return True


async def send_home_with_photo(
    chat_id: int,
    caption: str,
    rows: list[list[dict]],
    *,
    ui_cfg: dict | None = None,
    reply_to_message_id: int | None = None,
    pyro_message=None,
) -> bool:
    cfg = ui_cfg if ui_cfg is not None else await get_ui_config()
    photo_mode = str(cfg.get("home_photo_mode", "random") or "random").lower()
    if photo_mode == "off":
        return False

    if photo_mode == "custom":
        doc = await start_photos_collection.find_one(
            {"slot": -1},
            {"image_bytes": 1, "ext": 1, "botapi_file_id": 1, "file_id": 1},
        )
        botapi_fid = cfg.get("custom_banner_file_id") or (doc or {}).get("botapi_file_id") or ""
        if botapi_fid:
            ok, _ = await send_styled_photo(
                chat_id,
                photo_file_id=botapi_fid,
                caption=caption,
                rows=rows,
                parse_mode="HTML",
                reply_to_message_id=reply_to_message_id,
            )
            if ok:
                return True

        if doc and doc.get("image_bytes"):
            ext = doc.get("ext") or "jpg"
            ok, new_fid = await send_styled_photo(
                chat_id,
                photo_bytes=bytes(doc["image_bytes"]),
                filename=f"banner.{ext}",
                caption=caption,
                rows=rows,
                parse_mode="HTML",
                reply_to_message_id=reply_to_message_id,
            )
            if ok:
                if new_fid:
                    await start_photos_collection.update_one(
                        {"slot": -1}, {"$set": {"botapi_file_id": new_fid}}
                    )
                    await update_ui_config(custom_banner_file_id=new_fid)
                return True

        pyro_fid = cfg.get("custom_banner_pyro_id") or (doc or {}).get("file_id") or ""
        if pyro_fid:
            kb = to_pyrogram_markup(rows)
            try:
                if pyro_message is not None:
                    await pyro_message.reply_photo(
                        pyro_fid, caption=caption, reply_markup=kb, parse_mode=ParseMode.HTML, quote=True
                    )
                else:
                    await app.send_photo(
                        chat_id, pyro_fid, caption=caption, reply_markup=kb, parse_mode=ParseMode.HTML
                    )
                return True
            except Exception:
                pass

    return await _send_random_start_photo(
        chat_id,
        caption,
        rows,
        reply_to_message_id=reply_to_message_id,
        pyro_message=pyro_message,
    )


async def _send_start_photo(message, rows: list[list[dict]], caption: str | None = None, ui_cfg: dict | None = None):
    cap = caption or build_start_caption(ui_cfg=ui_cfg)
    return await send_home_with_photo(
        message.chat.id,
        cap,
        rows,
        ui_cfg=ui_cfg,
        reply_to_message_id=message.id,
        pyro_message=message,
    )


@bot_client.on(events.NewMessage(pattern=r'^/add(?:@\w+)?(?:\s|$)'))
async def add_premium_handler(event):
    if not await is_private_chat(event):
        await event.respond(
            "🙈 <b>Shh cutie!</b> Yeh command sirf private chat mein use karo, sabke saamne nahi~",
            parse_mode="html",
        )
        return
    user_id = event.sender_id
    if user_id not in OWNER_ID:
        await event.respond(
            "🚫 <i>Naughty! Yeh sirf mere boss (Owner) ke liye reserved hai 😘</i>",
            parse_mode="html",
        )
        return
    parts = (event.message.text or '').split()
    if len(parts) != 4:
        await event.respond(
            "✨ <b>Format galat hai, boss~</b>\n"
            "Use: <code>/add user_id duration_value duration_unit</code>\n"
            "Example: <code>/add 123456 1 week</code>",
            parse_mode="html",
        )
        return
    try:
        target_user_id = int(parts[1])
        duration_value = int(parts[2])
        duration_unit = parts[3].lower()
        if duration_value <= 0:
            await event.respond("⚠️ Duration value positive integer honi chahiye.")
            return
        if duration_unit not in VALID_UNITS:
            await event.respond(
                "⚠️ Invalid unit! Choose from: <code>min, hours, days, weeks, month, year, decades</code>",
                parse_mode="html",
            )
            return
        success, result = await add_premium_user(target_user_id, duration_value, duration_unit)
        if success:
            formatted_expiry = format_ist(result)
            await event.respond(
                f"💎 <b>VIP Access Granted!</b> ✨\n"
                f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                f"👤 <b>User:</b> <code>{target_user_id}</code>\n"
                f"⏳ <b>Valid Until:</b> <code>{formatted_expiry} (IST)</code>",
                parse_mode="html",
            )
            try:
                await bot_client.send_message(
                    target_user_id,
                    f"💎 <b>Hey Handsome~ Tumhare Liye VIP Surprise Hai!</b> 💋\n"
                    f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                    f"<blockquote>"
                    f"✨ Mubarak ho jaan! Ab tum mere <b>Premium Club</b> mein ho~\n"
                    f"⏳ <b>Mera VIP Saath:</b> <code>{formatted_expiry} (IST)</code>"
                    f"</blockquote>\n\n"
                    f"Ab jaldi <code>/start</code> dabao aur sirf mere saath time spend karo 😘",
                    parse_mode="html",
                )
            except Exception as notify_err:
                await event.respond(
                    f"⚠️ Database mein add ho gaya, par user ko notify nahi ho paaya: <code>{html.escape(str(notify_err))}</code>",
                    parse_mode="html",
                )
            await send_log_event(
                app,
                f"💎 <b>VIP Access Granted</b>\n"
                f"👤 <b>User:</b> <code>{target_user_id}</code>\n"
                f"⏳ <b>Duration:</b> <code>{duration_value} {html.escape(duration_unit)}</code>\n"
                f"🕒 <b>Expires:</b> <code>{formatted_expiry} IST</code>\n"
                f"👑 <b>By Owner:</b> <code>{user_id}</code>",
            )
        else:
            await event.respond(f"❌ Failed to add premium user: <code>{html.escape(str(result))}</code>", parse_mode="html")
    except ValueError:
        await event.respond("❌ Invalid user ID or duration value. Both must be integers.")
    except Exception as e:
        await event.respond(f"❌ Error: <code>{html.escape(str(e))}</code>", parse_mode="html")


@app.on_message(filters.command("start"))
async def start_handler(client, message):
    if not message.from_user:
        return

    uid = message.from_user.id
    if not await check_ban_and_notify(uid, chat_id=message.chat.id, pyro_message=message):
        return

    uname = message.from_user.first_name or "Cutie"
    username = getattr(message.from_user, "username", "") or ""
    parts = (message.text or "").split(maxsplit=1)
    payload = parts[1].strip() if len(parts) == 2 else ""

    ref_id = None
    if payload.startswith("ref_"):
        raw_ref = payload[4:].strip()
        if raw_ref.isdigit():
            ref_id = int(raw_ref)

    visit_info = await register_user_visit(
        uid,
        first_name=uname,
        username=username,
        referrer_id=ref_id,
    )
    if visit_info.get("is_new"):
        u_handle = f"@{html.escape(username)}" if username else "None"
        ref_line = (
            f"\n🤝 <b>Referred By:</b> <code>{visit_info['referred_by']}</code>"
            if visit_info.get("referred_by")
            else ""
        )
        await send_log_event(
            app,
            f"🆕 <b>New User Started Bot</b>\n"
            f"👤 <b>Name:</b> {html.escape(uname)}\n"
            f"🆔 <b>ID:</b> <code>{uid}</code>  •  <b>User:</b> {u_handle}{ref_line}",
        )

    inviter_id = visit_info.get("referred_by")
    if inviter_id and visit_info.get("reward_granted"):
        hrs_lbl = format_hours_label(visit_info.get("reward_hours", 24))
        exp_lbl = format_ist(visit_info.get("reward_expires"))
        try:
            await app.send_message(
                int(inviter_id),
                f"🎁 <b>Wah Jaan! Referral Milestone Poora Ho Gaya!</b> 💋\n"
                f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                f"<blockquote>"
                f"👥 <b>Total Referrals:</b> <code>{visit_info.get('inviter_count')}</code>\n"
                f"💎 <b>Free VIP Unlocked:</b> <code>+{hrs_lbl}</code>\n"
                f"⏳ <b>Valid Till:</b> <code>{exp_lbl} IST</code>"
                f"</blockquote>\n\n"
                f"<i>Apne doston ko laane ke liye shukriya, handsome~</i> 😘",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass
        await send_log_event(
            app,
            f"🎁 <b>Referral VIP Reward Granted</b>\n"
            f"👤 <b>Inviter:</b> <code>{inviter_id}</code> (<code>{visit_info.get('inviter_count')}/{visit_info.get('target')}</code>)\n"
            f"⏳ <b>Reward:</b> <code>+{hrs_lbl}</code> (until <code>{exp_lbl} IST</code>)",
        )
    elif inviter_id:
        try:
            await app.send_message(
                int(inviter_id),
                f"💘 <b>Cutie! Tumhare referral link se {html.escape(uname)} join hua~</b>\n"
                f"📊 <b>Progress:</b> <code>{visit_info.get('inviter_count')}/{visit_info.get('target')}</code>",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass

    if not await check_force_sub_or_prompt(
        client, uid, chat_id=message.chat.id, reply_to_message_id=message.id, pyro_message=message
    ):
        return

    settings = await get_bot_settings()
    ui_cfg = await get_ui_config()
    rows = build_home_rows(uid, settings, ui_cfg=ui_cfg)
    start_caption = build_start_caption(uname, ui_cfg=ui_cfg)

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
            tier_label = "Premium 💎" if tier == "premium" else "Freemium 🌸"
            verify_msg = (
                f"💖 <b>Mmm… Verification Complete, Jaan!</b> 💋\n"
                f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                f"<blockquote>"
                f"🎫 <b>Tier:</b> <code>{tier_label}</code>\n"
                f"📥 <b>Batch Limit:</b> <code>{limit_val}</code>\n"
                f"⏳ <b>Mera Saath Milega:</b> <code>{hrs_lbl}</code>\n"
                f"🕒 <b>Valid Till:</b> <code>{exp_lbl} IST</code>"
                f"</blockquote>\n\n"
                f"{start_caption}"
            )
            await send_styled_message(
                message.chat.id,
                verify_msg,
                rows=rows,
                parse_mode="HTML",
                reply_to_message_id=message.id,
                pyro_message=message,
            )
            return

        reason_map = {
            "already_used": "⚠️ <b>Aww jaan, yeh link toh pehle hi use ho chuka hai!</b> Naya fresh link lo na:",
            "wrong_user": "🚫 <b>Arre cutie! Yeh link kisi aur ke liye tha, tumhare liye nahi~</b> Apna link open karo:",
            "expired_link": "⌛ <b>Itni der kar di? Link expire ho gaya, baby!</b> Naya link banao:",
            "invalid": "❌ <b>Oops! Yeh token valid nahi hai, jaan~</b> Niche se phir se verify karo:",
        }
        notice = reason_map.get(v_res.get("reason"), reason_map["invalid"])
        if not has_access:
            prompt_text, prompt_rows = await build_generate_key_prompt(
                uid, user_name=uname, extra_notice=notice
            )
            await send_styled_message(
                message.chat.id,
                prompt_text,
                rows=prompt_rows,
                parse_mode="HTML",
                reply_to_message_id=message.id,
                pyro_message=message,
            )
            return

    if not has_access:
        cfg = await get_shortener_config()
        if cfg.get("enabled"):
            prompt_text, prompt_rows = await build_generate_key_prompt(uid, user_name=uname)
            await send_styled_message(
                message.chat.id,
                prompt_text,
                rows=prompt_rows,
                parse_mode="HTML",
                reply_to_message_id=message.id,
                pyro_message=message,
            )
            return

    try:
        sent = await _send_start_photo(message, rows, caption=start_caption, ui_cfg=ui_cfg)
        if sent:
            return
    except Exception as e:
        print(f"Could not send DB start photo: {e}", flush=True)

    await send_styled_message(
        message.chat.id,
        start_caption,
        rows=rows,
        parse_mode="HTML",
        reply_to_message_id=message.id,
        pyro_message=message,
    )


@app.on_callback_query(filters.regex(r"^start_home$"))
async def start_home_callback(client, callback_query):
    if not callback_query.from_user or not callback_query.message:
        return
    uid = callback_query.from_user.id
    if not await check_ban_and_notify(uid, chat_id=callback_query.message.chat.id):
        await callback_query.answer("🚫 Tumhara access ban kar diya gaya hai.", show_alert=True)
        return
    uname = callback_query.from_user.first_name or "Cutie"
    try:
        from plugins.settings import active_conversations as _set_convs
        _set_convs.pop(uid, None)
    except Exception:
        pass
    try:
        from plugins.shortener import _admin_input_state as _adm_state
        _adm_state.pop(uid, None)
    except Exception:
        pass
    try:
        from plugins.ui_editor import _ui_editor_state as _ui_state
        _ui_state.pop(uid, None)
    except Exception:
        pass
    try:
        from plugins.login import _clear_login_state
        await _clear_login_state(uid)
    except Exception:
        pass

    await callback_query.answer("🏠 Back to Home~")
    home_text, home_rows = await build_home_screen(uid, user_name=uname)
    msg = callback_query.message
    if getattr(msg, "media", None) or getattr(msg, "photo", None):
        await send_styled_message(
            msg.chat.id,
            home_text,
            rows=home_rows,
            parse_mode="HTML",
            pyro_client=client,
        )
        return
    await edit_styled_message(
        msg.chat.id,
        msg.id,
        home_text,
        rows=home_rows,
        parse_mode="HTML",
        pyro_message=msg,
    )


async def run_premium_plugin():
    global _seed_task
    _seed_task = asyncio.create_task(_seed_start_photos())
