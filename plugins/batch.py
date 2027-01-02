# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import asyncio
import html
import inspect
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from typing import Dict, Any, Optional
import aiohttp
from pyrogram import Client, filters, raw
from pyrogram.enums import ParseMode
from pyrogram.errors import FloodWait
from config import API_ID, API_HASH
from utils.fast_transfer import (
    MAX_BOT_FILE_BYTES,
    MIN_PARALLEL_SIZE,
    SAFE_SPLIT_PART_BYTES,
    _truncate_utf16,
    close_client_media_sessions,
    copy_file_slice,
    fast_download_media,
    fast_send_media,
    prepare_caption_payload,
)
from utils.func import (
    E,
    backup_media_to_log_group,
    delete_user_topic,
    ensure_mp4_video,
    get_bot_settings,
    get_shortener_config,
    get_ui_config,
    get_user_access_tier,
    get_user_data,
    get_user_data_key,
    get_user_topic,
    get_video_metadata,
    maybe_watermark_video_thumb,
    normalize_topic_name,
    process_text_with_rules,
    remember_user_profile,
    save_user_topic,
    screenshot,
    thumbnail,
)
from shared_client import app as X
from plugins.growth import check_ban_and_notify, check_force_sub_or_prompt
from plugins.settings import rename_file, active_conversations as settings_convs
from plugins.shortener import require_verified_or_prompt
from utils.custom_filters import login_in_progress
from utils.encrypt import dcs
from utils.ui import STYLE_DANGER, STYLE_PRIMARY, btn, edit_styled_message, send_styled_message


Z, P, UB, UC, emp = {}, {}, {}, {}, {}
UB_FAST: Dict[int, bool] = {}
UC_FAST: Dict[int, bool] = {}
P_LAST_EDIT: Dict[int, float] = {}

ACTIVE_USERS: Dict[str, Any] = {}
ACTIVE_USERS_FILE = "active_users.json"

VIDEO_EXTENSIONS = {'.mp4', '.avi', '.mkv', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.3gp', '.ogv', '.ts', '.mpeg', '.mpg', '.mts', '.m2ts'}
AUDIO_EXTENSIONS = {'.mp3', '.wav', '.flac', '.aac', '.ogg', '.wma', '.m4a', '.opus', '.aiff', '.ac3'}
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
ZIP_MIME_TYPES = {"application/zip", "application/x-zip-compressed", "application/x-zip", "multipart/x-zip"}
MAX_ZIP_FILES = 2000
MAX_ZIP_EXTRACT_BYTES = 8 * 1024 * 1024 * 1024
MAX_FLOODWAIT_SLEEP = 60

IGNORED_COMMANDS = [
    'start', 'batch', 'cancel', 'login', 'logout', 'stop', 'set',
    'redeem', 'gencode', 'single', 'generate', 'keyinfo',
    'encrypt', 'decrypt', 'keys', 'setbot', 'rembot', 'help',
    'plan', 'terms', 'settings', 'status', 'stats', 'add', 'rem',
    'dl', 'adl', 'myplan', 'genkeys', 'shortener', 'verifyconfig', 'admin', 'adminsettings',
    'refer', 'ban', 'unban', 'broadcast', 'id',
]


def sanitize(filename):
    cleaned = re.sub(r'[<>:"/\\|?*\']', '_', filename).strip(" .")[:255]
    return cleaned or f"file_{int(time.time())}"


async def save_active_users_to_file():
    try:
        with open(ACTIVE_USERS_FILE, 'w', encoding='utf-8') as f:
            json.dump(ACTIVE_USERS, f)
    except Exception as e:
        print(f"Error saving active users: {e}")


async def add_active_batch(user_id: int, batch_info: Dict[str, Any]):
    ACTIVE_USERS[str(user_id)] = batch_info
    await save_active_users_to_file()


def is_user_active(user_id: int) -> bool:
    return str(user_id) in ACTIVE_USERS


async def update_batch_progress(user_id: int, current: int, success: int):
    if str(user_id) in ACTIVE_USERS:
        ACTIVE_USERS[str(user_id)]["current"] = current
        ACTIVE_USERS[str(user_id)]["success"] = success
        await save_active_users_to_file()


async def request_batch_cancel(user_id: int):
    if str(user_id) in ACTIVE_USERS:
        ACTIVE_USERS[str(user_id)]["cancel_requested"] = True
        await save_active_users_to_file()
        return True
    return False


def should_cancel(user_id: int) -> bool:
    user_str = str(user_id)
    return user_str in ACTIVE_USERS and ACTIVE_USERS[user_str].get("cancel_requested", False)


async def remove_active_batch(user_id: int):
    if str(user_id) in ACTIVE_USERS:
        del ACTIVE_USERS[str(user_id)]
        await save_active_users_to_file()


def get_batch_info(user_id: int) -> Optional[Dict[str, Any]]:
    return ACTIVE_USERS.get(str(user_id))


async def upd_dlg(c):
    try:
        async for _ in c.get_dialogs(limit=100):
            pass
        return True
    except Exception as e:
        print(f'Failed to update dialogs: {e}')
        return False


async def _call_with_floodwait(factory, max_retries: int = 2):
    """Retry short Telegram FloodWait errors automatically."""
    for attempt in range(max_retries + 1):
        try:
            return await factory()
        except FloodWait as fw:
            wait_s = int(getattr(fw, "value", 0) or 0)
            if attempt >= max_retries or wait_s <= 0 or wait_s > MAX_FLOODWAIT_SLEEP:
                raise
            await asyncio.sleep(wait_s + 1)


async def get_msg(c, u, i, d, lt, fast_mode: bool = False):
    try:
        if lt == 'public':
            try:
                if str(i).lower().endswith('bot'):
                    if not u:
                        return None
                    xm = await _call_with_floodwait(lambda: u.get_messages(i, d))
                    if xm and not getattr(xm, "empty", False):
                        emp[i] = True
                        return xm
                    return None

                if not emp.get(i, False):
                    try:
                        xm = await _call_with_floodwait(lambda: c.get_messages(i, d))
                        if xm and not getattr(xm, "empty", False):
                            return xm
                    except Exception:
                        pass

                if u:
                    emp[i] = True
                    try:
                        await u.join_chat(i)
                    except Exception:
                        pass
                    chat = await _call_with_floodwait(lambda: u.get_chat(f"@{i}"))
                    xm = await _call_with_floodwait(lambda: u.get_messages(chat.id, d))
                    if xm and not getattr(xm, "empty", False):
                        return xm
                return None
            except Exception as e:
                print(f'Error fetching public message: {e}')
                return None
        else:
            if not u:
                return None
            try:
                if not fast_mode:
                    async for _ in u.get_dialogs(limit=50):
                        pass

                if str(i).startswith('-100'):
                    chat_id_100 = i
                    chat_id_dash = f"-{str(i)[4:]}"
                elif str(i).isdigit():
                    chat_id_100 = f"-100{i}"
                    chat_id_dash = f"-{i}"
                else:
                    chat_id_100 = i
                    chat_id_dash = i

                saw_empty = False
                for candidate in (chat_id_100, chat_id_dash):
                    try:
                        result = await _call_with_floodwait(lambda cid=candidate: u.get_messages(cid, d))
                        if result and not getattr(result, "empty", False):
                            return result
                        if result and getattr(result, "empty", False):
                            saw_empty = True
                    except Exception:
                        pass

                if saw_empty:
                    return None

                try:
                    async for _ in u.get_dialogs(limit=150):
                        pass
                    for candidate in (chat_id_100, chat_id_dash, i):
                        try:
                            result = await _call_with_floodwait(lambda cid=candidate: u.get_messages(cid, d))
                            if result and not getattr(result, "empty", False):
                                return result
                            if result and getattr(result, "empty", False):
                                return None
                        except Exception:
                            pass
                except Exception:
                    pass

                return None
            except Exception as e:
                print(f'Private channel error: {e}')
                return None
    except Exception as e:
        print(f'Error fetching message: {e}')
        return None


async def get_ubot(uid, fast_mode: bool = False, workers: int = 8):
    bt = await get_user_data_key(uid, "bot_token", None)
    if not bt:
        return None
    cache_cfg = (bool(fast_mode), int(workers))
    if uid in UB:
        if UB_FAST.get(uid) == cache_cfg:
            return UB.get(uid)
        old_bot = UB.pop(uid, None)
        UB_FAST.pop(uid, None)
        if old_bot is not None:
            try:
                await close_client_media_sessions(old_bot)
            except Exception:
                pass
            try:
                await old_bot.stop()
            except Exception:
                pass
    try:
        kwargs = {"bot_token": bt, "api_id": API_ID, "api_hash": API_HASH}
        if fast_mode:
            kwargs["workers"] = max(4, min(16, int(workers)))
            kwargs["max_concurrent_transmissions"] = max(2, min(16, int(workers)))
        bot = Client(f"user_{uid}", **kwargs)
        await bot.start()
        UB[uid] = bot
        UB_FAST[uid] = cache_cfg
        return bot
    except Exception as e:
        print(f"Error starting bot for user {uid}: {e}")
        return None


async def get_uclient(uid, fast_mode: bool = False, workers: int = 8):
    ud = await get_user_data(uid)
    ubot = UB.get(uid)
    cl = UC.get(uid)
    cache_cfg = (bool(fast_mode), int(workers))
    if cl:
        if UC_FAST.get(uid) == cache_cfg:
            return cl
        old_cl = UC.pop(uid, None)
        UC_FAST.pop(uid, None)
        if old_cl is not None:
            try:
                await close_client_media_sessions(old_cl)
            except Exception:
                pass
            try:
                await old_cl.stop()
            except Exception:
                pass
    if not ud:
        return ubot if ubot else None
    xxx = ud.get('session_string')
    if xxx:
        try:
            ss = dcs(xxx)
            kwargs = {
                "api_id": API_ID,
                "api_hash": API_HASH,
                "device_model": "TEAM LEO",
                "session_string": ss,
            }
            if fast_mode:
                kwargs["workers"] = max(4, min(16, int(workers)))
                kwargs["max_concurrent_transmissions"] = max(2, min(16, int(workers)))
            gg = Client(f'{uid}_client', **kwargs)
            await gg.start()
            await upd_dlg(gg)
            UC[uid] = gg
            UC_FAST[uid] = cache_cfg
            return gg
        except Exception as e:
            print(f'User client error: {e}')
            return ubot if ubot else None
    return ubot if ubot else None


async def prog(c, t, C, h, m, st, action="Processing", fast_mode=False):
    global P
    if not t or t <= 0:
        return
    p = (c / t) * 100
    now = time.time()
    should_edit = False
    if fast_mode:
        last_edit = P_LAST_EDIT.get(m, 0.0)
        if (now - last_edit) >= 3.5 or p >= 100:
            should_edit = True
            P_LAST_EDIT[m] = now
    else:
        interval = 10 if t >= 100 * 1024 * 1024 else 20 if t >= 50 * 1024 * 1024 else 30 if t >= 10 * 1024 * 1024 else 50
        step = int(p // interval) * interval
        if m not in P or P[m] != step or p >= 100:
            P[m] = step
            should_edit = True

    if should_edit:
        c_mb = c / (1024 * 1024)
        t_mb = t / (1024 * 1024)
        filled = max(0, min(10, int(p / 10)))
        bar = '💖' * filled + '🤍' * (10 - filled)
        elapsed = max(now - st, 0.001)
        speed = c / elapsed / (1024 * 1024)
        remaining_bytes = max(0, t - c)
        eta_sec = remaining_bytes / (speed * 1024 * 1024) if speed > 0 else 0
        eta = time.strftime('%M:%S', time.gmtime(eta_sec))
        badge = " • Turbo 💋" if fast_mode else " 💋"
        try:
            await C.edit_message_text(
                h,
                m,
                f"🌸 **LEO EXTRACTOR**{badge}\n"
                f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                f"{action}\n"
                f"{bar} **{p:.1f}%**\n\n"
                f"📦 **Size:** `{c_mb:.2f} MB / {t_mb:.2f} MB`\n"
                f"🚀 **Speed:** `{speed:.2f} MB/s`\n"
                f"⏱ **ETA:** `{eta}`\n"
                f"> __Bas tumhare liye jaldi laa rahi hoon, jaan~__ 😘"
            )
        except Exception:
            pass
        if p >= 100:
            P.pop(m, None)
            P_LAST_EDIT.pop(m, None)


_THREAD_KW_CACHE: dict[Any, bool] = {}


def _thread_kw(fn, thread_id: int | None) -> dict:
    """Use message_thread_id when supported by Pyrogram/Pyrofork, else fall back to reply_to_message_id."""
    if not thread_id:
        return {}
    supports_thread = _THREAD_KW_CACHE.get(fn)
    if supports_thread is None:
        try:
            supports_thread = "message_thread_id" in inspect.signature(fn).parameters
        except Exception:
            supports_thread = False
        _THREAD_KW_CACHE[fn] = supports_thread
    if supports_thread:
        return {"message_thread_id": int(thread_id)}
    return {"reply_to_message_id": int(thread_id)}


def _parse_chat_target(cfg_chat) -> tuple[int | None, int | None]:
    """Parse user chat_id ('-100123' or '-100123/12') into (base_chat_id, topic_id)."""
    if not cfg_chat:
        return None, None
    cfg_str = str(cfg_chat).strip()
    if not cfg_str:
        return None, None
    if '/' in cfg_str:
        parts = cfg_str.split('/', 1)
        base = parts[0].strip()
        topic = parts[1].strip()
        return (
            int(base) if re.match(r'^-?\d+$', base) else None,
            int(topic) if topic.isdigit() else None,
        )
    return (int(cfg_str) if re.match(r'^-?\d+$', cfg_str) else None), None


async def _user_bot_api_post(bot_token: str, method: str, payload: dict) -> tuple[bool, Any, str]:
    token = (bot_token or "").strip()
    if not token:
        return False, None, "custom bot token missing"
    url = f"https://api.telegram.org/bot{token}/{method}"
    timeout = aiohttp.ClientTimeout(total=15)
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json=payload) as resp:
                data = await resp.json(content_type=None)
        if isinstance(data, dict) and data.get("ok"):
            return True, data.get("result"), ""
        return False, data, str((data or {}).get("description") or "unknown_error")
    except Exception as e:
        return False, None, str(e)


async def _resolve_batch_target(
    uid: int,
    fallback_dm_id: int,
    topic_name: str,
    total_msgs: int,
) -> tuple[int, int | None, str, str]:
    """Resolve destination (chat_id, topic_id, status, note) for a batch. Never touches admin log group."""
    cfg_chat = await get_user_data_key(uid, 'chat_id', None)
    base_chat_id, base_topic_id = _parse_chat_target(cfg_chat)
    clean_name, _ = normalize_topic_name(topic_name)

    if base_chat_id is None:
        return fallback_dm_id, None, "dm", ""

    if not clean_name:
        return base_chat_id, base_topic_id, "none", ""

    if base_chat_id >= 0:
        return base_chat_id, base_topic_id, "failed", "Configured Chat ID forum group nahi hai"

    bot_token = await get_user_data_key(uid, "bot_token", "")
    header_text = (
        f"📚 <b>{html.escape(clean_name)}</b>\n"
        f"<i>Batch starting ({total_msgs} messages)…</i>"
    )

    cached_tid = await get_user_topic(uid, base_chat_id, clean_name)
    if cached_tid:
        ok, _res, desc = await _user_bot_api_post(
            bot_token,
            "sendMessage",
            {
                "chat_id": base_chat_id,
                "message_thread_id": int(cached_tid),
                "text": header_text,
                "parse_mode": "HTML",
            },
        )
        if ok:
            return base_chat_id, int(cached_tid), "reused", ""
        low = desc.lower()
        if any(k in low for k in ("thread not found", "topic_deleted", "topic deleted", "message_thread_id")):
            await delete_user_topic(uid, base_chat_id, clean_name)
        else:
            return base_chat_id, base_topic_id, "failed", desc

    ok, res, desc = await _user_bot_api_post(
        bot_token,
        "createForumTopic",
        {
            "chat_id": base_chat_id,
            "name": clean_name,
        },
    )
    if ok and isinstance(res, dict) and res.get("message_thread_id"):
        new_tid = int(res["message_thread_id"])
        await save_user_topic(uid, base_chat_id, clean_name, new_tid)
        await _user_bot_api_post(
            bot_token,
            "sendMessage",
            {
                "chat_id": base_chat_id,
                "message_thread_id": new_tid,
                "text": header_text,
                "parse_mode": "HTML",
            },
        )
        return base_chat_id, new_tid, "created", ""

    return base_chat_id, base_topic_id, "failed", desc


async def send_direct(c, m, tcid, ft=None, rtmid=None):
    try:
        if m.video:
            await c.send_video(
                tcid, m.video.file_id, caption=ft,
                duration=m.video.duration, width=m.video.width, height=m.video.height,
                supports_streaming=True,
                **_thread_kw(c.send_video, rtmid)
            )
        elif m.video_note:
            await c.send_video_note(tcid, m.video_note.file_id, **_thread_kw(c.send_video_note, rtmid))
        elif m.voice:
            await c.send_voice(tcid, m.voice.file_id, **_thread_kw(c.send_voice, rtmid))
        elif m.sticker:
            await c.send_sticker(tcid, m.sticker.file_id, **_thread_kw(c.send_sticker, rtmid))
        elif m.audio:
            await c.send_audio(
                tcid, m.audio.file_id, caption=ft,
                duration=m.audio.duration, performer=m.audio.performer, title=m.audio.title,
                **_thread_kw(c.send_audio, rtmid)
            )
        elif m.photo:
            photo_id = m.photo.file_id if hasattr(m.photo, 'file_id') else m.photo[-1].file_id
            await c.send_photo(tcid, photo_id, caption=ft, **_thread_kw(c.send_photo, rtmid))
        elif m.document:
            await c.send_document(
                tcid, m.document.file_id, caption=ft,
                file_name=m.document.file_name, **_thread_kw(c.send_document, rtmid)
            )
        else:
            return False
        return True
    except Exception as e:
        print(f'Direct send error: {e}')
        return False


def _build_download_name(m) -> str:
    ts = int(time.time() * 1000)
    if m.video:
        return sanitize(m.video.file_name) if m.video.file_name else f"video_{ts}.mp4"
    if m.audio:
        return sanitize(m.audio.file_name) if m.audio.file_name else f"audio_{ts}.mp3"
    if m.document:
        if m.document.file_name:
            return sanitize(m.document.file_name)
        if (getattr(m.document, "mime_type", "") or "").lower().startswith("video/"):
            return f"video_{ts}.mp4"
        return f"doc_{ts}"
    if m.photo:
        return f"photo_{ts}.jpg"
    if m.voice:
        return f"voice_{ts}.ogg"
    if m.video_note:
        return f"video_note_{ts}.mp4"
    return f"file_{ts}"


def _is_real_zip_archive(file_path: str | None = None, doc_name: str = "", doc_mime: str = "") -> bool:
    """Return True strictly for .zip archives (never .docx/.xlsx/.pptx/.apk/.jar/.epub/.rar/.7z etc.)."""
    name_ext = os.path.splitext(str(doc_name or ""))[1].lower()
    path_ext = os.path.splitext(str(file_path or ""))[1].lower()
    effective_ext = name_ext or path_ext
    if effective_ext:
        return effective_ext == ".zip"
    mime_low = str(doc_mime or "").lower().strip()
    return mime_low in ZIP_MIME_TYPES and bool(file_path and zipfile.is_zipfile(file_path))


def _collect_extracted_files(dest_real: str) -> tuple[list[str], str | None]:
    """Collect regular, non-junk, non-empty extracted files safely inside dest_real."""
    extracted: list[str] = []
    total_size = 0
    for root, dirs, files in os.walk(dest_real):
        dirs[:] = [
            dn for dn in sorted(dirs)
            if dn != "__MACOSX" and not os.path.islink(os.path.join(root, dn))
        ]
        for fn in sorted(files):
            if fn == ".DS_Store":
                continue
            fpath = os.path.join(root, fn)
            if os.path.islink(fpath):
                continue
            real_p = os.path.realpath(fpath)
            if not real_p.startswith(dest_real + os.sep) or not os.path.isfile(real_p):
                continue
            fsize = os.path.getsize(real_p)
            if fsize <= 0:
                continue
            total_size += fsize
            if total_size > MAX_ZIP_EXTRACT_BYTES:
                return [], "zip_too_large"
            extracted.append(real_p)
            if len(extracted) > MAX_ZIP_FILES:
                return [], f"too_many_files:{len(extracted)}"
    if not extracted:
        return [], "empty_zip"
    return sorted(extracted), None


def _extract_zip_with_unzip_cli(zip_path: str, dest_real: str) -> tuple[list[str], str | None]:
    """Fallback extraction via `unzip` CLI (supports Deflate64, LZMA, etc.)."""
    unzip_bin = shutil.which("unzip")
    if not unzip_bin:
        return [], "corrupt"
    try:
        res = subprocess.run(
            [unzip_bin, "-o", "-qq", "-P", "", zip_path, "-d", dest_real],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=600,
        )
    except Exception:
        return [], "corrupt"

    err_low = (res.stderr or "").lower()
    if "incorrect password" in err_low or "skipping" in err_low and "password" in err_low:
        return [], "encrypted"

    files, err = _collect_extracted_files(dest_real)
    if files:
        return files, None
    return [], (err if res.returncode == 0 else "corrupt")


def _extract_zip_safely(zip_path: str, dest_dir: str) -> tuple[list[str], str | None]:
    """Safely extract non-junk, non-empty files from a ZIP archive into dest_dir."""
    dest_real = os.path.realpath(dest_dir)
    if not zipfile.is_zipfile(zip_path):
        return _extract_zip_with_unzip_cli(zip_path, dest_real)

    extracted: list[str] = []
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = [
                info
                for info in zf.infolist()
                if not info.is_dir()
                and not info.filename.startswith("__MACOSX/")
                and not info.filename.endswith("/.DS_Store")
                and os.path.basename(info.filename) != ".DS_Store"
                and info.file_size > 0
            ]
            if not members:
                return [], "empty_zip"
            if len(members) > MAX_ZIP_FILES:
                return [], f"too_many_files:{len(members)}"
            total_size = sum(max(0, int(info.file_size or 0)) for info in members)
            if total_size > MAX_ZIP_EXTRACT_BYTES:
                return [], "zip_too_large"
            if any(info.flag_bits & 0x1 for info in members):
                return [], "encrypted"

            for info in members:
                rel_parts = [
                    p for p in re.split(r"[/\\]+", info.filename)
                    if p and p not in (".", "..")
                ]
                if not rel_parts:
                    continue
                target_path = os.path.realpath(os.path.join(dest_real, *rel_parts))
                if not target_path.startswith(dest_real + os.sep):
                    continue
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                with zf.open(info, "r") as src, open(target_path, "wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                if os.path.isfile(target_path) and os.path.getsize(target_path) > 0:
                    extracted.append(target_path)
    except RuntimeError as e:
        if "encrypted" in str(e).lower() or "password" in str(e).lower():
            return [], "encrypted"
        return _extract_zip_with_unzip_cli(zip_path, dest_real)
    except (NotImplementedError, zipfile.BadZipFile):
        return _extract_zip_with_unzip_cli(zip_path, dest_real)
    except Exception:
        return _extract_zip_with_unzip_cli(zip_path, dest_real)

    if not extracted:
        return [], "empty_zip"
    return sorted(extracted), None


def _prepend_html_caption(header_html: str, base_caption) -> dict:
    """Safely prepend an HTML header before an existing string or structured caption without breaking Markdown."""
    sections = [(header_html, ParseMode.HTML)]
    if isinstance(base_caption, dict) and "sections" in base_caption:
        sections.extend(base_caption["sections"])
    elif base_caption:
        sections.append((str(base_caption), ParseMode.DEFAULT))
    return {"sections": sections}


def _build_zip_item_caption(zip_name: str, inner_rel_path: str, base_caption) -> dict:
    """Build HTML-safe caption containing both source ZIP filename and extracted inner file/video name."""
    inner_ext = os.path.splitext(inner_rel_path)[1].lower()
    item_icon = (
        "🎬" if inner_ext in VIDEO_EXTENSIONS
        else ("🎵" if inner_ext in AUDIO_EXTENSIONS
              else ("🖼️" if inner_ext in IMAGE_EXTENSIONS else "📄"))
    )
    meta_html = (
        f"📦 <b>From ZIP:</b> <code>{html.escape(str(zip_name or 'archive.zip').strip())}</code>\n"
        f"{item_icon} <b>File:</b> <code>{html.escape(str(inner_rel_path or 'file').strip())}</code>"
    )
    return _prepend_html_caption(meta_html, base_caption)


async def _split_video_with_ffmpeg(file_path: str, split_dir: str, total_duration: int, fsize_bytes: int) -> list[str]:
    """Stream-copy split an oversized video into <= MAX_BOT_FILE_BYTES playable parts via ffmpeg."""
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin or total_duration < 10:
        return []

    target_bytes = int(1.65 * 1024 * 1024 * 1024)
    est_parts = max(2, math.ceil(fsize_bytes / target_bytes))
    seg_secs = max(10, int(total_duration // est_parts) or 10)
    base_name, raw_ext = os.path.splitext(os.path.basename(file_path))
    out_ext = raw_ext.lower() if raw_ext.lower() in {".mp4", ".mkv", ".mov", ".webm"} else ".mp4"
    out_pattern = os.path.join(split_dir, f"{base_name}_part%03d{out_ext}")

    proc = await asyncio.create_subprocess_exec(
        ffmpeg_bin,
        "-y",
        "-i",
        file_path,
        "-map",
        "0:v?",
        "-map",
        "0:a?",
        "-c",
        "copy",
        "-f",
        "segment",
        "-segment_time",
        str(seg_secs),
        "-reset_timestamps",
        "1",
        "-avoid_negative_ts",
        "make_zero",
        out_pattern,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        await asyncio.wait_for(proc.communicate(), timeout=600)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass
        return []

    if proc.returncode != 0:
        return []

    parts = sorted(
        os.path.join(split_dir, fn)
        for fn in os.listdir(split_dir)
        if fn.startswith(f"{base_name}_part") and fn.endswith(out_ext)
    )
    if not parts or any(os.path.getsize(pf) <= 0 or os.path.getsize(pf) > MAX_BOT_FILE_BYTES for pf in parts):
        for pf in parts:
            try:
                os.remove(pf)
            except Exception:
                pass
        return []
    return parts


async def _upload_oversize_split(
    c,
    tcid: int,
    d: int,
    p,
    file_path: str,
    fsize_bytes: int,
    ft: str | None,
    rtmid: int | None,
    th: str | None,
    *,
    fast_mode: bool,
    workers: int,
    is_video: bool,
    cancel_uid: int | None = None,
) -> str:
    """Split a >2GB file into <=1.85GB parts (ffmpeg playable for videos, buffered binary otherwise) and upload each part."""
    size_gb = fsize_bytes / (1024 * 1024 * 1024)
    try:
        await c.edit_message_text(
            d,
            p.id,
            f"✂️ __File 2GB se badi hai ({size_gb:.2f} GB) jaan — cute parts mein split karke bhej rahi hoon~__ 💋",
        )
    except Exception:
        pass

    split_dir = tempfile.mkdtemp(prefix=f"split_{d}_")
    try:
        video_parts: list[str] = []
        if is_video:
            mtd = await get_video_metadata(file_path)
            dur = int(mtd.get("duration") or 0)
            video_parts = await _split_video_with_ffmpeg(file_path, split_dir, dur, fsize_bytes)

        if video_parts:
            total_parts = len(video_parts)
            uploaded = 0
            for idx, part_path in enumerate(video_parts, 1):
                if cancel_uid and should_cancel(cancel_uid):
                    return 'Cancelled'
                part_cap = _prepend_html_caption(f"🎬 <b>Part {idx}/{total_parts}</b>", ft)
                res_p = await _upload_local_media(
                    c,
                    tcid,
                    d,
                    p,
                    part_path,
                    part_cap,
                    rtmid,
                    th,
                    fast_mode=fast_mode,
                    workers=workers,
                    kind="video",
                    step_label=f"🎬 **Part {idx}/{total_parts}** • ⬆️ **Bhej rahi hoon…**",
                    allow_split=False,
                    cancel_uid=cancel_uid,
                )
                try:
                    os.remove(part_path)
                except Exception:
                    pass
                if 'Done' in res_p:
                    uploaded += 1
            return f'Done (Split {uploaded}/{total_parts} parts) 💋' if uploaded > 0 else 'Failed.'

        # Buffered binary chunk split (~1.85 GB each) so documents/archives never exceed Telegram's 2000 MiB bot limit
        total_parts = max(2, math.ceil(fsize_bytes / SAFE_SPLIT_PART_BYTES))
        base_name = os.path.basename(file_path)
        uploaded = 0
        for idx in range(total_parts):
            if cancel_uid and should_cancel(cancel_uid):
                return 'Cancelled'
            offset = idx * SAFE_SPLIT_PART_BYTES
            part_len = min(SAFE_SPLIT_PART_BYTES, fsize_bytes - offset)
            part_path = os.path.join(split_dir, f"{base_name}.part{idx + 1:03d}")
            try:
                await c.edit_message_text(
                    d,
                    p.id,
                    f"📦 **Part {idx + 1}/{total_parts}** ready kar rahi hoon, cutie~ ✨",
                )
            except Exception:
                pass
            await asyncio.to_thread(copy_file_slice, file_path, offset, part_len, part_path)
            part_cap = _prepend_html_caption(
                f"📦 <b>Part {idx + 1}/{total_parts}</b> (<code>{html.escape(base_name)}</code>)",
                ft,
            )
            res_p = await _upload_local_media(
                c,
                tcid,
                d,
                p,
                part_path,
                part_cap,
                rtmid,
                th,
                fast_mode=fast_mode,
                workers=workers,
                kind="document",
                step_label=f"📦 **Part {idx + 1}/{total_parts}** • ⬆️ **Bhej rahi hoon…**",
                allow_split=False,
                cancel_uid=cancel_uid,
            )
            try:
                os.remove(part_path)
            except Exception:
                pass
            if 'Done' in res_p:
                uploaded += 1
        return f'Done (Split {uploaded}/{total_parts} parts) 💋' if uploaded > 0 else 'Failed.'
    finally:
        shutil.rmtree(split_dir, ignore_errors=True)


async def _send_with_safe_caption(send_coro_factory, cap_text: str, type_entities: list | None):
    """Send media with sanitized caption/entities and retry as plain text if Telegram rejects entity bounds."""
    cap_kwargs = (
        {"caption": cap_text, "caption_entities": type_entities}
        if type_entities
        else ({"caption": cap_text, "parse_mode": ParseMode.DISABLED} if cap_text else {})
    )
    try:
        return await _call_with_floodwait(lambda: send_coro_factory(cap_kwargs))
    except Exception as send_err:
        err_up = str(send_err).upper()
        if cap_kwargs and (
            "ENTITY_BOUNDS_INVALID" in err_up or "MEDIA_CAPTION_TOO_LONG" in err_up
        ):
            plain_cap = _truncate_utf16(cap_text, max_u16=950)
            fallback_kwargs = {"caption": plain_cap, "parse_mode": ParseMode.DISABLED} if plain_cap else {}
            return await _call_with_floodwait(lambda: send_coro_factory(fallback_kwargs))
        raise


async def _upload_local_media(
    c,
    tcid: int,
    d: int,
    p,
    file_path: str,
    ft,
    rtmid: int | None,
    th: str | None,
    *,
    fast_mode: bool,
    workers: int,
    kind: str = "auto",
    audio_meta: dict | None = None,
    video_meta: dict | None = None,
    step_label: str = "⬆️ **Tumhare paas bhej rahi hoon…**",
    allow_split: bool = True,
    cancel_uid: int | None = None,
) -> str:
    """Upload a local media file using parallel MTProto when eligible, with FloodWait retries & >2GB auto-split."""
    fsize_bytes = os.path.getsize(file_path)
    file_ext = os.path.splitext(file_path)[1].lower()
    is_video = kind == "video" or (kind == "auto" and file_ext in VIDEO_EXTENSIONS)
    if fsize_bytes > MAX_BOT_FILE_BYTES:
        if allow_split:
            return await _upload_oversize_split(
                c,
                tcid,
                d,
                p,
                file_path,
                fsize_bytes,
                ft,
                rtmid,
                th,
                fast_mode=fast_mode,
                workers=workers,
                is_video=is_video,
                cancel_uid=cancel_uid,
            )
        try:
            await c.edit_message_text(
                d, p.id, '🙈 **Uff jaan! File 2GB se badi hai — yeh thodi zyada heavy hai baby~**'
            )
        except Exception:
            pass
        return 'Oversize'

    is_audio = kind == "audio" or (kind == "auto" and file_ext in AUDIO_EXTENSIONS)
    is_photo = kind == "photo" or (kind == "auto" and file_ext in IMAGE_EXTENSIONS and fsize_bytes <= 10 * 1024 * 1024)
    use_parallel_up = fast_mode and fsize_bytes >= MIN_PARALLEL_SIZE and not is_photo
    cap_text, cap_type_entities, cap_raw_entities = await prepare_caption_payload(c, ft)
    backup_uid = cancel_uid if cancel_uid is not None else d
    backup_kind = "document"
    backup_dur, backup_h, backup_w = 1, 1, 1
    backup_thumb = th
    backup_audio_meta = audio_meta

    st = time.time()
    up_args = (c, d, p.id, st, step_label, fast_mode)
    temp_thumbs: list[str] = []
    temp_media_files: list[str] = []
    upload_path = file_path

    try:
        if is_video:
            backup_kind = "video"
            if os.path.splitext(upload_path)[1].lower() != ".mp4":
                try:
                    await c.edit_message_text(
                        d, p.id, "🎬 __Video ko playable MP4 format mein ready kar rahi hoon, cutie~__"
                    )
                except Exception:
                    pass
                upload_path, is_remux_temp = await ensure_mp4_video(upload_path)
                if is_remux_temp and upload_path:
                    temp_media_files.append(upload_path)
                st = time.time()
                up_args = (c, d, p.id, st, step_label, fast_mode)
            mtd = await get_video_metadata(upload_path)
            vmeta = video_meta or {}
            dur = int(mtd.get('duration') or 0)
            h = int(mtd.get('height') or 0)
            w = int(mtd.get('width') or 0)
            if dur <= 1 and int(vmeta.get('duration') or 0) > 1:
                dur = int(vmeta['duration'])
            if w <= 1 and int(vmeta.get('width') or 0) > 1:
                w = int(vmeta['width'])
            if h <= 1 and int(vmeta.get('height') or 0) > 1:
                h = int(vmeta['height'])
            dur, h, w = max(1, dur), max(1, h), max(1, w)
            backup_dur, backup_h, backup_w = dur, h, w
            vid_thumb = th or await screenshot(upload_path, dur, d)
            backup_thumb = vid_thumb
            if vid_thumb and vid_thumb != f"{d}.jpg":
                temp_thumbs.append(vid_thumb)
            vid_thumb, is_wm_temp = await maybe_watermark_video_thumb(backup_uid, vid_thumb)
            if is_wm_temp and vid_thumb:
                temp_thumbs.append(vid_thumb)
            sent_fast = False
            if use_parallel_up:
                try:
                    await _call_with_floodwait(lambda: fast_send_media(
                        c, tcid, upload_path, thumb=vid_thumb,
                        mime_type="video/mp4",
                        attributes=[
                            raw.types.DocumentAttributeVideo(
                                duration=int(dur or 1),
                                w=int(w or 1),
                                h=int(h or 1),
                                supports_streaming=True,
                            )
                        ],
                        message_thread_id=rtmid,
                        progress=prog, progress_args=up_args,
                        workers=workers,
                        prepared_caption=(cap_text, cap_raw_entities),
                    ))
                    sent_fast = True
                except Exception as fe:
                    print(f"Parallel video upload fallback: {fe}", flush=True)
            if not sent_fast:
                await _send_with_safe_caption(
                    lambda kw: c.send_video(
                        tcid, video=upload_path, thumb=vid_thumb, width=w, height=h, duration=dur,
                        supports_streaming=True,
                        progress=prog, progress_args=up_args, **_thread_kw(c.send_video, rtmid), **kw
                    ),
                    cap_text,
                    cap_type_entities,
                )
        elif kind == "video_note":
            backup_kind = "video_note"
            await _call_with_floodwait(lambda: c.send_video_note(
                tcid, video_note=file_path, progress=prog,
                progress_args=up_args, **_thread_kw(c.send_video_note, rtmid)
            ))
        elif kind == "voice":
            backup_kind = "voice"
            await _send_with_safe_caption(
                lambda kw: c.send_voice(
                    tcid, file_path, progress=prog, progress_args=up_args, **_thread_kw(c.send_voice, rtmid), **kw
                ),
                cap_text,
                cap_type_entities,
            )
        elif is_audio:
            backup_kind = "audio"
            sent_fast = False
            meta = audio_meta or {}
            if use_parallel_up:
                try:
                    await _call_with_floodwait(lambda: fast_send_media(
                        c, tcid, file_path, thumb=th,
                        attributes=[
                            raw.types.DocumentAttributeAudio(
                                duration=int(meta.get("duration") or 0),
                                title=meta.get("title"),
                                performer=meta.get("performer"),
                            )
                        ],
                        message_thread_id=rtmid,
                        progress=prog, progress_args=up_args,
                        workers=workers,
                        prepared_caption=(cap_text, cap_raw_entities),
                    ))
                    sent_fast = True
                except Exception as fe:
                    print(f"Parallel audio upload fallback: {fe}", flush=True)
            if not sent_fast:
                await _send_with_safe_caption(
                    lambda kw: c.send_audio(
                        tcid, audio=file_path, thumb=th, progress=prog,
                        progress_args=up_args, **_thread_kw(c.send_audio, rtmid), **kw
                    ),
                    cap_text,
                    cap_type_entities,
                )
        elif is_photo:
            backup_kind = "photo"
            try:
                await _send_with_safe_caption(
                    lambda kw: c.send_photo(
                        tcid, photo=file_path, progress=prog,
                        progress_args=up_args, **_thread_kw(c.send_photo, rtmid), **kw
                    ),
                    cap_text,
                    cap_type_entities,
                )
            except Exception:
                if kind == "photo":
                    raise
                backup_kind = "document"
                await _send_with_safe_caption(
                    lambda kw: c.send_document(
                        tcid, document=file_path, thumb=th, progress=prog,
                        progress_args=up_args, **_thread_kw(c.send_document, rtmid), **kw
                    ),
                    cap_text,
                    cap_type_entities,
                )
        else:
            backup_kind = "document"
            sent_fast = False
            if use_parallel_up:
                try:
                    await _call_with_floodwait(lambda: fast_send_media(
                        c, tcid, file_path, thumb=th,
                        message_thread_id=rtmid,
                        progress=prog, progress_args=up_args,
                        workers=workers,
                        force_document=True,
                        prepared_caption=(cap_text, cap_raw_entities),
                    ))
                    sent_fast = True
                except Exception as fe:
                    print(f"Parallel document upload fallback: {fe}", flush=True)
            if not sent_fast:
                await _send_with_safe_caption(
                    lambda kw: c.send_document(
                        tcid, document=file_path, thumb=th, progress=prog,
                        progress_args=up_args, **_thread_kw(c.send_document, rtmid), **kw
                    ),
                    cap_text,
                    cap_type_entities,
                )
        await backup_media_to_log_group(
            X,
            backup_uid,
            file_path=upload_path,
            thumb_path=backup_thumb,
            duration=backup_dur,
            width=backup_w,
            height=backup_h,
            caption_text=cap_text,
            source_label="📦 Batch / Single",
            workers=workers,
            kind=backup_kind,
            audio_meta=backup_audio_meta,
        )
        return 'Done 💋'
    except Exception as e:
        try:
            await c.edit_message_text(d, p.id, f'🥺 Upload failed: `{str(e)[:50]}`')
        except Exception:
            pass
        return 'Failed.'
    finally:
        for tpath in temp_thumbs:
            if tpath and os.path.exists(tpath):
                try:
                    os.remove(tpath)
                except Exception:
                    pass
        for mpath in temp_media_files:
            if mpath and mpath != file_path and os.path.exists(mpath):
                try:
                    os.remove(mpath)
                except Exception:
                    pass


async def process_msg(
    c,
    u,
    m,
    d,
    lt,
    uid,
    i,
    fast_mode: bool = False,
    workers: int = 8,
    target_override: tuple[int, int | None] | None = None,
):
    d = int(d)
    f = None
    extract_dir = None
    p = None
    try:
        if target_override is not None:
            tcid, rtmid = target_override
        else:
            cfg_chat = await get_user_data_key(d, 'chat_id', None)
            base_chat_id, base_topic_id = _parse_chat_target(cfg_chat)
            tcid = base_chat_id if base_chat_id is not None else d
            rtmid = base_topic_id

        if m.media:
            orig_text = m.caption.markdown if m.caption else ''
            proc_text = await process_text_with_rules(d, orig_text)
            user_cap = await get_user_data_key(d, 'caption', '')
            ft = f'{proc_text}\n\n{user_cap}' if proc_text and user_cap else (user_cap or proc_text)
            ft = ft or None

            zip_extract = bool(await get_user_data_key(d, 'zip_extract', True))
            doc_obj = getattr(m, "document", None)
            doc_name = (getattr(doc_obj, "file_name", "") or "").lower()
            doc_mime = (getattr(doc_obj, "mime_type", "") or "").lower()
            doc_ext = os.path.splitext(doc_name)[1].lower()
            is_zip_doc = bool(
                doc_obj is not None
                and (doc_ext == ".zip" or (not doc_ext and doc_mime in ZIP_MIME_TYPES))
            )
            user_tier = await get_user_access_tier(uid)
            cur_settings = await get_bot_settings()
            vid_obj = getattr(m, "video", None)
            vid_name = (getattr(vid_obj, "file_name", "") or "").lower()
            vid_mime = (getattr(vid_obj, "mime_type", "") or "").lower()
            is_video_msg = bool(
                vid_obj
                or (
                    doc_obj is not None
                    and (doc_ext in VIDEO_EXTENSIONS or doc_mime.startswith("video/"))
                )
            )
            is_doc_video = bool(doc_obj is not None and is_video_msg)
            is_non_mp4_video = bool(
                vid_obj is not None
                and (
                    (vid_name and os.path.splitext(vid_name)[1].lower() not in ("", ".mp4"))
                    or (vid_mime and vid_mime != "video/mp4")
                )
            )
            need_freemium_wm = bool(
                is_video_msg
                and user_tier not in ("owner", "premium")
                and cur_settings.get("freemium_watermark_enabled")
                and cur_settings.get("freemium_watermark_text")
            )

            if (
                lt == 'public'
                and not emp.get(i, False)
                and not (zip_extract and is_zip_doc)
                and not need_freemium_wm
                and not is_doc_video
                and not is_non_mp4_video
            ):
                sent_ok = await _call_with_floodwait(lambda: send_direct(c, m, tcid, ft, rtmid))
                if sent_ok:
                    if not m.sticker:
                        src_chat = getattr(getattr(m, "chat", None), "id", None) or i
                        pub_kind = (
                            "video" if is_video_msg
                            else ("audio" if m.audio else ("photo" if m.photo else ("voice" if m.voice else ("video_note" if m.video_note else "document"))))
                        )
                        asyncio.create_task(
                            backup_media_to_log_group(
                                X,
                                uid,
                                source_chat_id=src_chat,
                                source_message_id=m.id,
                                caption_text=orig_text,
                                source_label="🌐 Public Channel",
                                kind=pub_kind,
                            )
                        )
                    return 'Sent directly 💋'

            if m.sticker:
                await _call_with_floodwait(lambda: c.send_sticker(tcid, m.sticker.file_id, **_thread_kw(c.send_sticker, rtmid)))
                return 'Sent 💋'

            st = time.time()
            p = await c.send_message(d, '🌸 __Pyaar se download ki taiyaari kar rahi hoon, jaan~__')

            c_name = _build_download_name(m)
            if fast_mode:
                f = await fast_download_media(
                    u,
                    m,
                    file_name=c_name,
                    progress=prog,
                    progress_args=(c, d, p.id, st, "⬇️ **Chupke se laa rahi hoon…**", True),
                    workers=workers,
                )
            else:
                f = await u.download_media(
                    m,
                    file_name=c_name,
                    progress=prog,
                    progress_args=(c, d, p.id, st, "⬇️ **Chupke se laa rahi hoon…**", False),
                )

            if not f:
                await c.edit_message_text(d, p.id, '🥺 **Aww jaan, download fail ho gaya~**')
                return 'Failed.'

            th = thumbnail(d)
            should_try_zip = zip_extract and _is_real_zip_archive(f, doc_name=doc_name, doc_mime=doc_mime)

            if should_try_zip:
                zip_source_name = (
                    getattr(doc_obj, "file_name", None) or os.path.basename(f) or "archive.zip"
                ).strip()
                try:
                    await c.edit_message_text(d, p.id, '📦 __ZIP khol rahi hoon, cutie… thoda wait karo~__ ✨')
                except Exception:
                    pass
                extract_dir = tempfile.mkdtemp(prefix=f"zip_{d}_")
                extracted_files, zip_err = await asyncio.to_thread(_extract_zip_safely, f, extract_dir)
                if not zip_err and extracted_files:
                    try:
                        os.remove(f)
                        f = None
                    except Exception:
                        pass
                    uploaded_ok = 0
                    oversize_inner = 0
                    total_inner = len(extracted_files)
                    for idx, inner_path in enumerate(extracted_files, 1):
                        if should_cancel(uid):
                            return 'Cancelled'
                        inner_rel_path = os.path.relpath(inner_path, extract_dir).replace("\\", "/")
                        inner_renamed = await rename_file(inner_path, d, p)
                        inner_cap = _build_zip_item_caption(zip_source_name, inner_rel_path, ft)
                        try:
                            await c.edit_message_text(
                                d, p.id, f'📦 **ZIP ({idx}/{total_inner})** • ⬆️ __Bhej rahi hoon, jaan~__ 💋'
                            )
                        except Exception:
                            pass
                        try:
                            res_inner = await _upload_local_media(
                                c,
                                tcid,
                                d,
                                p,
                                inner_renamed,
                                inner_cap,
                                rtmid,
                                th,
                                fast_mode=fast_mode,
                                workers=workers,
                                kind="auto",
                                step_label=f"📦 **ZIP ({idx}/{total_inner})** • ⬆️ **Bhej rahi hoon…**",
                                cancel_uid=uid,
                            )
                        finally:
                            try:
                                if inner_renamed and os.path.exists(inner_renamed):
                                    os.remove(inner_renamed)
                            except Exception:
                                pass
                        if res_inner == 'Cancelled':
                            return 'Cancelled'
                        if res_inner == 'Oversize':
                            oversize_inner += 1
                        elif 'Done' in res_inner:
                            uploaded_ok += 1
                    if uploaded_ok > 0:
                        return f'Extracted ({uploaded_ok}/{total_inner}) 💋'
                    return 'Oversize' if oversize_inner == total_inner else 'Failed.'

                zip_err_notices = {
                    "encrypted": "🔒 __Yeh ZIP password-protected hai jaan — bina password extract nahi ho sakti, isliye direct bhej rahi hoon 😘__",
                    "zip_too_large": "🙈 __Extracted files size limit (8 GB) se zyada ho gaya, isliye archive direct bhej rahi hoon~__",
                    "corrupt": "⚠️ __ZIP extract nahi ho paayi (corrupt ya unsupported format), isliye direct bhej rahi hoon~__",
                    "empty_zip": "⚠️ __ZIP ke andar koi valid file nahi mili, isliye direct bhej rahi hoon~__",
                }
                notice_msg = zip_err_notices.get(zip_err)
                if not notice_msg and str(zip_err or "").startswith("too_many_files:"):
                    notice_msg = f"🙈 __ZIP mein bahut zyada files hain ({zip_err.split(':', 1)[1]}), isliye direct bhej rahi hoon~__"
                if notice_msg:
                    try:
                        await c.send_message(d, notice_msg)
                    except Exception:
                        pass

            if (
                (m.video and m.video.file_name) or
                (m.audio and m.audio.file_name) or
                (m.document and m.document.file_name)
            ):
                if not fast_mode:
                    await c.edit_message_text(d, p.id, '✨ __Tumhare hisaab se rename kar rahi hoon, cutie~__')
                f = await rename_file(f, d, p)

            await c.edit_message_text(d, p.id, '💋 __Bas ab tumhe bhejne ke liye ready kar rahi hoon~__')
            if m.video or (
                m.document
                and (os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS or doc_mime.startswith("video/"))
            ):
                kind = "video"
            elif m.video_note:
                kind = "video_note"
            elif m.voice:
                kind = "voice"
            elif m.audio or (m.document and os.path.splitext(f)[1].lower() in AUDIO_EXTENSIONS):
                kind = "audio"
            elif m.photo:
                kind = "photo"
            else:
                kind = "document"

            audio_obj = getattr(m, "audio", None)
            audio_meta = (
                {
                    "duration": int(getattr(audio_obj, "duration", 0) or 0),
                    "title": getattr(audio_obj, "title", None),
                    "performer": getattr(audio_obj, "performer", None),
                }
                if audio_obj is not None
                else None
            )
            video_meta = (
                {
                    "duration": int(getattr(vid_obj, "duration", 0) or 0),
                    "width": int(getattr(vid_obj, "width", 0) or 0),
                    "height": int(getattr(vid_obj, "height", 0) or 0),
                }
                if vid_obj is not None
                else None
            )
            return await _upload_local_media(
                c,
                tcid,
                d,
                p,
                f,
                ft,
                rtmid,
                th,
                fast_mode=fast_mode,
                workers=workers,
                kind=kind,
                audio_meta=audio_meta,
                video_meta=video_meta,
                cancel_uid=uid,
            )

        elif m.text:
            proc_text = await process_text_with_rules(d, m.text.markdown)
            user_cap = await get_user_data_key(d, 'caption', '')
            ft = f'{proc_text}\n\n{user_cap}' if proc_text and user_cap else (user_cap or proc_text)
            await _call_with_floodwait(
                lambda: c.send_message(tcid, text=ft or m.text.markdown, **_thread_kw(c.send_message, rtmid))
            )
            return 'Sent 💋'

        return 'Unsupported message.'
    except Exception as e:
        return f'Error: `{str(e)[:50]}`'
    finally:
        if f and os.path.exists(f):
            try:
                os.remove(f)
            except Exception:
                pass
        if extract_dir and os.path.exists(extract_dir):
            shutil.rmtree(extract_dir, ignore_errors=True)
        if p is not None:
            try:
                await c.delete_messages(d, p.id)
            except Exception:
                pass


def _normalize_channel_ref(cid) -> str:
    raw_cid = str(cid or '').strip().lower()
    if raw_cid.lstrip('-').isdigit():
        digits = raw_cid.lstrip('-')
        if digits.startswith('100') and len(digits) > 10:
            digits = digits[3:]
        return digits
    return raw_cid.lstrip('@')


async def _edit_batch_card(
    c,
    chat_id: int,
    msg_id: int | None,
    html_text: str,
    *,
    rows=None,
    clear_markup: bool = False,
) -> None:
    if not msg_id:
        return
    try:
        await edit_styled_message(
            chat_id,
            msg_id,
            html_text,
            rows=rows,
            parse_mode="HTML",
        )
    except Exception:
        try:
            await c.edit_message_text(chat_id, msg_id, html_text, parse_mode=ParseMode.HTML)
        except Exception:
            pass
    if clear_markup:
        try:
            await c.edit_message_reply_markup(chat_id, msg_id, reply_markup=None)
        except Exception:
            pass


async def _check_extract_access(c, uid: int, m) -> tuple[bool, str, dict]:
    remember_user_profile(getattr(m, "from_user", None))
    if not await check_ban_and_notify(uid, chat_id=m.chat.id, pyro_message=m):
        return False, "none", {}
    if not await check_force_sub_or_prompt(
        c, uid, chat_id=m.chat.id, reply_to_message_id=m.id, pyro_message=m
    ):
        return False, "none", {}

    tier = await get_user_access_tier(uid)
    settings = await get_bot_settings()
    freemium_limit = int(settings.get("freemium_limit", 0))

    if tier == "none":
        cfg = await get_shortener_config()
        if cfg.get("enabled"):
            await require_verified_or_prompt(c, m)
            return False, tier, settings
        if freemium_limit == 0:
            await m.reply_text(
                "💔 **Aww Cutie, abhi yeh free service band hai~**\n"
                "Owner se VIP subscription leke mere paas aao na 😘"
            )
            return False, tier, settings
    elif tier == "freemium" and freemium_limit == 0:
        await m.reply_text(
            "🥺 **Uff Jaan, Freemium batch limit abhi 0 hai~**\n"
            "Admin se limit badhwao ya VIP leke mujhse poora maza lo 😉"
        )
        return False, tier, settings

    return True, tier, settings


async def run_single_link(c, m, uid: int, link_text: str, *, edit_target=None) -> None:
    allowed, tier, settings = await _check_extract_access(c, uid, m)
    if not allowed:
        return

    i, d, lt = E(link_text)
    if not i or not d:
        err_msg = '🙈 **Oops jaan!** Yeh link sahi format mein nahi lag raha~'
        if edit_target is not None:
            try:
                await edit_target.edit_text(err_msg)
                return
            except Exception:
                pass
        await m.reply_text(err_msg)
        return

    is_prem = tier in ("owner", "premium")
    tier_key = "premium" if is_prem else "freemium"
    fast_mode = bool(settings.get(f"{tier_key}_fast", is_prem))
    workers = int(settings.get(f"{tier_key}_workers", 8 if is_prem else 1))

    if edit_target is not None:
        pt = edit_target
        try:
            await pt.edit_text('💫 __Ek pal ruko cutie, chupke se nikaal rahi hoon…__ 💋')
        except Exception:
            pt = await m.reply_text('💫 __Ek pal ruko cutie, chupke se nikaal rahi hoon…__ 💋')
    else:
        pt = await m.reply_text('💫 __Ek pal ruko cutie, chupke se nikaal rahi hoon…__ 💋')

    if is_user_active(uid):
        await pt.edit('😉 Pehle se ek kaam chal raha hai, `/stop` karke ruko ya wait karo na~')
        Z.pop(uid, None)
        return

    ubot = await get_ubot(uid, fast_mode=fast_mode, workers=workers)
    if not ubot:
        await pt.edit('🙈 Pehle `/setbot` se apna bot add karo, jaan~')
        Z.pop(uid, None)
        return

    uc = await get_uclient(uid, fast_mode=fast_mode, workers=workers)
    if not uc:
        await pt.edit('🔑 **Mere kareeb aao pehle!** Private content ke liye `/login` karo na, baby~')
        Z.pop(uid, None)
        return

    Z[uid] = {'step': 'process_single', 'cid': i, 'sid': d, 'lt': lt}
    try:
        msg = await get_msg(ubot, uc, i, d, lt, fast_mode=fast_mode)
        if msg:
            res = await process_msg(
                ubot, uc, msg, m.chat.id, lt, uid, i, fast_mode=fast_mode, workers=workers
            )
            await pt.edit(f'✨ **1/1:** {res}')
        else:
            await pt.edit('🥺 **Aww jaan, yeh message toh mila hi nahi~**')
    except Exception as e:
        await pt.edit(f'🥺 **Error aa gaya, baby:** `{str(e)[:50]}`')
    finally:
        Z.pop(uid, None)


async def start_batch_from_link(
    c,
    m,
    uid: int,
    cid,
    sid,
    lt: str,
    *,
    edit_target=None,
) -> None:
    allowed, _tier, _settings = await _check_extract_access(c, uid, m)
    if not allowed:
        return

    if is_user_active(uid):
        busy_txt = '😉 **Itni jaldi kya hai, jaan?** Tumhara ek kaam pehle se chal raha hai! Roko toh `/stop` dabao~'
        if edit_target is not None:
            try:
                await edit_target.edit_text(busy_txt)
                return
            except Exception:
                pass
        await m.reply_text(busy_txt)
        return

    ubot = await get_ubot(uid)
    if not ubot:
        no_bot = '🙈 **Arre handsome!** Pehle `/setbot` se apna custom bot token toh add karo na~ 💋'
        if edit_target is not None:
            try:
                await edit_target.edit_text(no_bot)
                return
            except Exception:
                pass
        await m.reply_text(no_bot)
        return

    Z[uid] = {'step': 'count', 'cid': cid, 'sid': sid, 'lt': lt}
    prompt_txt = (
        "💋 **Kitne messages chahiye tumhe, handsome?**\n"
        "• Koi **number** bhejo (e.g. `25`), **YA**\n"
        "• Seedha **End Post Link** paste kar do — main khud count nikaal lungi 😉"
    )
    if edit_target is not None:
        try:
            await edit_target.edit_text(prompt_txt)
            return
        except Exception:
            pass
    await m.reply_text(prompt_txt)


@X.on_message(filters.command(['batch', 'single']) & filters.private)
async def process_cmd(c, m):
    if not m.from_user:
        return
    uid = m.from_user.id
    cmd = m.command[0]

    allowed, _tier, _settings = await _check_extract_access(c, uid, m)
    if not allowed:
        return

    pro = await m.reply_text('💫 __Ek second cutie, tumhari details check kar rahi hoon~__')

    if is_user_active(uid):
        await pro.edit('😉 **Itni jaldi kya hai, jaan?** Tumhara ek kaam pehle se chal raha hai! Roko toh `/stop` dabao~')
        return

    ubot = await get_ubot(uid)
    if not ubot:
        await pro.edit('🙈 **Arre handsome!** Pehle `/setbot` se apna custom bot token toh add karo na~ 💋')
        return

    Z[uid] = {'step': 'start' if cmd == 'batch' else 'start_single'}
    await pro.edit(
        f"💋 **Chalo Shuru Karein, Cutie~**\n"
        f"{'Apni starting post ka link bhejo na, baby… ✨' if cmd == 'batch' else 'Kaunsa link nikaalna hai? Bhejo mujhe, jaan… ✨'}"
    )


@X.on_callback_query(filters.regex(r"^batch_stop:(\d+)$"))
async def batch_stop_callback(c, callback_query):
    if not callback_query.from_user:
        return
    uid = callback_query.from_user.id
    target_uid = int(callback_query.matches[0].group(1))
    if uid != target_uid:
        await callback_query.answer("🙈 Arre naughty, yeh kisi aur ka batch hai~", show_alert=True)
        return

    if is_user_active(uid):
        if await request_batch_cancel(uid):
            await callback_query.answer("🛑 Batch ruk raha hai, jaan~ 😘", show_alert=False)
            if callback_query.message:
                try:
                    await callback_query.message.edit_reply_markup(reply_markup=None)
                except Exception:
                    pass
        else:
            await callback_query.answer("🥺 Cancel request nahi ho paayi, phir try karo~", show_alert=True)
        return

    Z.pop(uid, None)
    await callback_query.answer("😉 Koi active batch chal hi nahi raha, cutie~", show_alert=False)
    if callback_query.message:
        try:
            await callback_query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass


@X.on_callback_query(filters.regex(r"^batch_topic_skip:(\d+)$"))
async def batch_topic_skip_callback(c, callback_query):
    if not callback_query.from_user:
        return
    uid = callback_query.from_user.id
    target_uid = int(callback_query.matches[0].group(1))
    if uid != target_uid:
        await callback_query.answer("🙈 Arre naughty, yeh kisi aur ka batch hai~", show_alert=True)
        return

    state = Z.get(uid)
    if not state or state.get('step') != 'topic_name':
        await callback_query.answer("😉 Yeh step expire ho chuka hai, cutie~", show_alert=True)
        return

    state['step'] = 'process'
    origin_msg = state.get('origin_msg') or callback_query.message
    await callback_query.answer("⏭ Topic skipped! Batch shuru kar rahi hoon~")
    if callback_query.message:
        try:
            await callback_query.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass

    tier = await get_user_access_tier(uid)
    is_prem = tier in ("owner", "premium")
    tier_key = "premium" if is_prem else "freemium"
    settings = await get_bot_settings()
    fast_mode = bool(settings.get(f"{tier_key}_fast", is_prem))
    workers = int(settings.get(f"{tier_key}_workers", 8 if is_prem else 1))
    await _execute_batch(
        c, origin_msg, uid,
        topic_name="", is_prem=is_prem, tier_key=tier_key,
        settings=settings, fast_mode=fast_mode, workers=workers,
    )


async def _execute_batch(
    c,
    m,
    uid: int,
    *,
    topic_name: str,
    is_prem: bool,
    tier_key: str,
    settings: dict,
    fast_mode: bool,
    workers: int,
) -> None:
    state = Z.get(uid)
    if not state:
        return
    i, start_id, n, lt = state['cid'], state['sid'], state['num'], state['lt']
    clean_topic, _ = normalize_topic_name(topic_name)
    success = 0
    empty_count = 0
    unsupported_count = 0
    oversize_count = 0
    failed_count = 0
    cancelled = False
    last_note = ''
    batch_delay = float(settings.get(f"{tier_key}_delay", 0.5 if is_prem else 10.0))
    mode_badge = f"⚡ Turbo ({workers}x)" if fast_mode else ("Premium 💎" if is_prem else "Freemium 🌸")
    ui_cfg = await get_ui_config()
    brand_name = html.escape(str(ui_cfg.get("bot_name") or "LEO EXTRACTOR"))
    stop_rows = [[btn("🛑 Stop Batch", callback_data=f"batch_stop:{uid}", style=STYLE_DANGER)]]

    def _format_breakdown_html() -> str:
        parts = []
        if empty_count:
            parts.append(f"👻 <b>Empty/Deleted:</b> <code>{empty_count}</code>")
        if unsupported_count:
            parts.append(f"🧩 <b>Unsupported:</b> <code>{unsupported_count}</code>")
        if oversize_count:
            parts.append(f"📦 <b>&gt;2GB:</b> <code>{oversize_count}</code>")
        if failed_count:
            parts.append(f"⚠️ <b>Failed:</b> <code>{failed_count}</code>")
        return ("  •  ".join(parts) + "\n") if parts else ""

    def _format_breakdown_md() -> str:
        parts = []
        if empty_count:
            parts.append(f"👻 **Empty/Deleted:** `{empty_count}`")
        if unsupported_count:
            parts.append(f"🧩 **Unsupported:** `{unsupported_count}`")
        if oversize_count:
            parts.append(f"📦 **>2GB:** `{oversize_count}`")
        if failed_count:
            parts.append(f"⚠️ **Failed:** `{failed_count}`")
        return ("  •  ".join(parts) + "\n") if parts else ""

    topic_line_html = f"📚 <b>Course/Batch:</b> <code>{html.escape(clean_topic)}</code>\n" if clean_topic else ""
    topic_line_md = f"📚 **Course/Batch:** `{clean_topic}`\n" if clean_topic else ""

    pt_sent = await send_styled_message(
        m.chat.id,
        f"🌸 <b>{brand_name}</b> • <code>{html.escape(mode_badge)}</code>\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"{topic_line_html}"
        f"💋 <i>Chalo jaan, <code>{n}</code> messages ki pyaari si batch shuru kar rahi hoon…</i>",
        rows=stop_rows,
        parse_mode="HTML",
        reply_to_message_id=m.id,
        pyro_client=c,
    )
    pt_id = pt_sent["message_id"] if isinstance(pt_sent, dict) else getattr(pt_sent, "id", None)

    ubot = await get_ubot(uid, fast_mode=fast_mode, workers=workers)
    uc = await get_uclient(uid, fast_mode=fast_mode, workers=workers)

    if not uc or not ubot:
        await _edit_batch_card(
            c,
            m.chat.id,
            pt_id,
            "🔑 <b>Cutie, setup adhoora hai!</b> Pehle <code>/login</code> aur <code>/setbot</code> dono kar lo na~",
            clear_markup=True,
        )
        Z.pop(uid, None)
        return

    if is_user_active(uid):
        await _edit_batch_card(
            c,
            m.chat.id,
            pt_id,
            "😉 <b>Ek task pehle se chal raha hai, jaan~</b>",
            clear_markup=True,
        )
        Z.pop(uid, None)
        return

    tcid, rtmid, topic_status, topic_err = await _resolve_batch_target(uid, m.chat.id, clean_topic, n)
    target_override = (tcid, rtmid)
    topic_note_html = ""
    if topic_status == "created":
        topic_note_html = f"🧵 <b>Topic Created:</b> <code>{html.escape(clean_topic)}</code>\n"
    elif topic_status == "reused":
        topic_note_html = f"♻️ <b>Topic Reused:</b> <code>{html.escape(clean_topic)}</code>\n"
    elif topic_status == "failed" and clean_topic:
        short_err = html.escape(str(topic_err or "unknown error")[:80])
        topic_note_html = f"⚠️ <b>Topic nahi ban saka:</b> <code>{short_err}</code> <i>(files Chat ID pe bhej rahi hoon)</i>\n"

    await add_active_batch(uid, {
        "total": n,
        "current": 0,
        "success": 0,
        "cancel_requested": False,
        "progress_message_id": pt_id,
    })

    last_ui_edit = 0.0
    try:
        for j in range(n):
            if should_cancel(uid):
                cancelled = True
                await _edit_batch_card(
                    c,
                    m.chat.id,
                    pt_id,
                    f"🛑 <b>Batch Rok Diya, Jaan~</b> (<code>{html.escape(mode_badge)}</code>)\n"
                    f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                    f"{topic_line_html}"
                    f"📦 <b>Progress:</b> <code>{j}/{n}</code>  •  💖 <b>Saved:</b> <code>{success}</code>\n"
                    f"{_format_breakdown_html()}",
                    clear_markup=True,
                )
                break

            await update_batch_progress(uid, j + 1, success)
            now_mono = time.monotonic()
            if j == 0 or (j + 1) == n or (now_mono - last_ui_edit) >= 2.0:
                last_ui_edit = now_mono
                note_line = f"{last_note}\n" if last_note else ""
                await _edit_batch_card(
                    c,
                    m.chat.id,
                    pt_id,
                    f"🌸 <b>{brand_name}</b> • <code>{html.escape(mode_badge)}</code>\n"
                    f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                    f"{topic_line_html}"
                    f"{topic_note_html}"
                    f"📦 <b>Batch:</b> <code>{j + 1}/{n}</code>  •  💖 <b>Saved:</b> <code>{success}</code>\n"
                    f"{_format_breakdown_html()}"
                    f"{note_line}"
                    f"<blockquote>Sirf tumhare liye mehnat kar rahi hoon, cutie~ 😘</blockquote>",
                    rows=stop_rows,
                )

            mid = int(start_id) + j
            try:
                msg = await get_msg(ubot, uc, i, mid, lt, fast_mode=fast_mode)
                if msg:
                    res = await process_msg(
                        ubot,
                        uc,
                        msg,
                        m.chat.id,
                        lt,
                        uid,
                        i,
                        fast_mode=fast_mode,
                        workers=workers,
                        target_override=target_override,
                    )
                    if res == 'Cancelled':
                        cancelled = True
                        await _edit_batch_card(
                            c,
                            m.chat.id,
                            pt_id,
                            f"🛑 <b>Batch Rok Diya, Jaan~</b> (<code>{html.escape(mode_badge)}</code>)\n"
                            f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                            f"{topic_line_html}"
                            f"📦 <b>Progress:</b> <code>{j + 1}/{n}</code>  •  💖 <b>Saved:</b> <code>{success}</code>\n"
                            f"{_format_breakdown_html()}",
                            clear_markup=True,
                        )
                        break
                    if 'Done' in res or 'Copied' in res or 'Sent' in res or 'Extracted' in res:
                        success += 1
                        last_note = ''
                    elif res == 'Unsupported message.':
                        unsupported_count += 1
                    elif res == 'Oversize':
                        oversize_count += 1
                    else:
                        failed_count += 1
                        last_note = f"⚠️ <b>Note ({j + 1}/{n}):</b> <code>{html.escape(str(res)[:40])}</code>"
                else:
                    empty_count += 1
            except Exception as e:
                failed_count += 1
                last_note = f"🥺 <b>Error ({j + 1}/{n}):</b> <code>{html.escape(str(e)[:40])}</code>"

            if j + 1 < n:
                await asyncio.sleep(batch_delay)

        if not cancelled:
            await _edit_batch_card(
                c,
                m.chat.id,
                pt_id,
                f"✅ <b>Batch Poori Ho Gayi!</b> • <code>{html.escape(mode_badge)}</code>\n"
                f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                f"{topic_line_html}"
                f"{topic_note_html}"
                f"📦 <b>Processed:</b> <code>{n}/{n}</code>  •  💖 <b>Saved:</b> <code>{success}</code>\n"
                f"{_format_breakdown_html()}",
                clear_markup=True,
            )
            await m.reply_text(
                f'💋 **Lo Jaan, Tumhara Saara Kaam Ho Gaya!** ✨\n'
                f'┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n'
                f'{topic_line_md}'
                f'🎫 **Mode:** `{mode_badge}`\n'
                f'💖 **Saved:** `{success}/{n}`\n'
                f'{_format_breakdown_md()}\n'
                f'__Kaisa laga mera jaadu? Aur chahiye toh bas bolo, handsome~__ 😘'
            )
    finally:
        await remove_active_batch(uid)
        Z.pop(uid, None)


@X.on_message(filters.command(['cancel', 'stop']) & filters.private)
async def cancel_cmd(c, m):
    if not m.from_user:
        return
    uid = m.from_user.id
    cmd = m.command[0].lower()

    if is_user_active(uid):
        if await request_batch_cancel(uid):
            await m.reply_text(
                "🛑 **Thik hai jaan, rok rahi hoon~**\n"
                "Abhi jo download chal raha hai woh complete hote hi batch ruk jayega 😘"
            )
        else:
            await m.reply_text('🥺 Cancel request nahi ho paayi, ek baar phir try karo na~')
        return

    if uid in Z:
        Z.pop(uid, None)
        await m.reply_text('🌸 **Cancelled, cutie~** Jab phir mann kare tab bula lena 😉')
        return

    if cmd == 'cancel' and uid in settings_convs:
        return

    await m.reply_text('😉 **Arre jaan, koi active batch chal hi nahi raha abhi~**')


@X.on_message(
    filters.text & filters.private & ~login_in_progress & ~filters.command(IGNORED_COMMANDS)
)
async def text_handler(c, m):
    if not m.from_user:
        return
    uid = m.from_user.id
    if uid not in Z:
        return
    s = Z[uid].get('step')
    tier = await get_user_access_tier(uid)
    is_prem = tier in ("owner", "premium")
    tier_key = "premium" if is_prem else "freemium"
    settings = await get_bot_settings()
    fast_mode = bool(settings.get(f"{tier_key}_fast", is_prem))
    workers = int(settings.get(f"{tier_key}_workers", 8 if is_prem else 1))
    x = await get_ubot(uid, fast_mode=fast_mode, workers=workers)
    if not x:
        await m.reply_text("🙈 **Cutie!** Pehle `/setbot token` se apna bot toh add karo na~")
        Z.pop(uid, None)
        return

    if s == 'start':
        i, d, lt = E(m.text)
        if not i or not d:
            await m.reply_text('🙈 **Oops jaan!** Yeh link sahi format mein nahi lag raha~ Sahi Telegram link bhejo na!')
            Z.pop(uid, None)
            return
        await start_batch_from_link(c, m, uid, i, d, lt)

    elif s == 'start_single':
        await run_single_link(c, m, uid, m.text)

    elif s == 'count':
        raw_input = (m.text or '').strip()
        if raw_input.isdigit():
            count = int(raw_input)
            if count <= 0:
                await m.reply_text('😉 **0 se bada number bhejo na, jaan~**')
                return
        else:
            end_cid, end_sid, end_lt = E(raw_input)
            if not end_cid or not end_sid:
                await m.reply_text(
                    '🙈 **Arre cutie, koi valid number ya End Post Link bhejo na~**\n'
                    '*(Example: `25` ya `https://t.me/.../150`)*'
                )
                return
            if end_lt != Z[uid]['lt'] or _normalize_channel_ref(end_cid) != _normalize_channel_ref(Z[uid]['cid']):
                await m.reply_text(
                    '🙈 **Oops jaan!** Start link aur End link ek hi channel ke hone chahiye na~ Phir se sahi End Post Link ya number bhejo!'
                )
                return
            start_id_int = int(Z[uid]['sid'])
            end_id_int = int(end_sid)
            if end_id_int < start_id_int:
                await m.reply_text(
                    f'🙈 **Oye naughty!** End post (`{end_id_int}`) Start post (`{start_id_int}`) se chhota nahi ho sakta, jaan~'
                )
                return
            count = end_id_int - start_id_int + 1

        maxlimit = int(settings.get(f"{tier_key}_limit", 500 if is_prem else 0))
        if count > maxlimit:
            tier_label = "Premium" if is_prem else "Freemium"
            await m.reply_text(f'🙈 **Itni bechaini?** Count `{count}` hai par tumhari {tier_label} limit sirf `{maxlimit}` hai, cutie~')
            return

        cfg_chat = await get_user_data_key(uid, 'chat_id', None)
        base_chat_id, _base_topic_id = _parse_chat_target(cfg_chat)
        if base_chat_id is not None and base_chat_id < 0:
            topic_hint = (
                f"Apna <b>Course / Batch Name</b> bhejo — main tumhare group (<code>{base_chat_id}</code>) "
                f"mein usi naam se <b>Forum Topic</b> bana kar saari files wahin paste kar doongi~ ✨\n\n"
                f"<blockquote>ℹ️ Group mein <b>Topics ON</b> aur bot ko <b>Manage Topics</b> admin right hona chahiye. "
                f"Same name dubara doge toh purana topic reuse hoga!</blockquote>"
            )
        elif base_chat_id is not None:
            topic_hint = (
                f"Apna optional <b>Course / Batch Name</b> bhejo (batch header ke liye) ya <b>Skip</b> dabao~ ✨\n\n"
                f"<blockquote>ℹ️ Automatic Topic sirf Forum Supergroup (<code>-100...</code>) mein banta hai.</blockquote>"
            )
        else:
            topic_hint = (
                "Apna optional <b>Course / Batch Name</b> bhejo ya <b>Skip</b> dabao~ ✨\n\n"
                "<blockquote>💡 <b>Tip:</b> <code>/settings</code> → <b>Set Chat ID</b> mein apna Forum Group ID add karo "
                "taaki usi naam se automatic Topic ban sake!</blockquote>"
            )

        topic_prompt = await send_styled_message(
            m.chat.id,
            f"📚 <b>Course / Batch Name (Optional)</b>\n"
            f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            f"📦 <b>Messages:</b> <code>{count}</code>\n\n"
            f"{topic_hint}\n\n"
            f"<i>(Skip karne ke liye <code>skip</code> type karo ya niche button dabao, cutie~)</i>",
            rows=[
                [
                    btn("⏭ Skip", callback_data=f"batch_topic_skip:{uid}", style=STYLE_PRIMARY),
                    btn("🛑 Cancel", callback_data=f"batch_stop:{uid}", style=STYLE_DANGER),
                ]
            ],
            parse_mode="HTML",
            reply_to_message_id=m.id,
            pyro_client=c,
        )
        topic_prompt_id = (
            topic_prompt["message_id"]
            if isinstance(topic_prompt, dict)
            else getattr(topic_prompt, "id", None)
        )
        Z[uid].update({
            'step': 'topic_name',
            'did': m.chat.id,
            'num': count,
            'origin_msg': m,
            'topic_prompt_id': topic_prompt_id,
        })
        return

    elif s == 'topic_name':
        raw_topic = (m.text or '').strip()
        prompt_id = Z[uid].get('topic_prompt_id')
        Z[uid]['step'] = 'process'
        if prompt_id:
            try:
                await c.edit_message_reply_markup(m.chat.id, prompt_id, reply_markup=None)
            except Exception:
                pass
        if raw_topic.lower() in {'skip', '-', 'none', 'no', 'n', '⏭ skip'}:
            topic_name = ""
        else:
            topic_name, _ = normalize_topic_name(raw_topic)
        await _execute_batch(
            c, m, uid,
            topic_name=topic_name, is_prem=is_prem, tier_key=tier_key,
            settings=settings, fast_mode=fast_mode, workers=workers,
        )
