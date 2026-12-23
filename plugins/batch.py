# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import os
import re
import shutil
import tempfile
import time
import asyncio
import json
import zipfile
from typing import Dict, Any, Optional
from pyrogram import Client, filters, raw
from pyrogram.errors import FloodWait
from config import API_ID, API_HASH
from utils.fast_transfer import (
    MIN_PARALLEL_SIZE,
    close_client_media_sessions,
    fast_download_media,
    fast_send_media,
)
from utils.func import get_bot_settings, get_user_data, screenshot, thumbnail, get_video_metadata
from utils.func import get_shortener_config, get_user_access_tier, get_user_data_key, process_text_with_rules, E
from shared_client import app as X
from plugins.settings import rename_file, active_conversations as settings_convs
from plugins.shortener import require_verified_or_prompt
from utils.custom_filters import login_in_progress
from utils.encrypt import dcs


Z, P, UB, UC, emp = {}, {}, {}, {}, {}
UB_FAST: Dict[int, bool] = {}
UC_FAST: Dict[int, bool] = {}
P_LAST_EDIT: Dict[int, float] = {}

ACTIVE_USERS: Dict[str, Any] = {}
ACTIVE_USERS_FILE = "active_users.json"

VIDEO_EXTENSIONS = {'.mp4', '.avi', '.mkv', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.3gp', '.ogv'}
AUDIO_EXTENSIONS = {'.mp3', '.wav', '.flac', '.aac', '.ogg', '.wma', '.m4a', '.opus', '.aiff', '.ac3'}
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp'}
MAX_ZIP_FILES = 500
MAX_ZIP_EXTRACT_BYTES = 4 * 1024 * 1024 * 1024
MAX_BOT_FILE_BYTES = 2 * 1024 * 1024 * 1024
MAX_FLOODWAIT_SLEEP = 60

IGNORED_COMMANDS = [
    'start', 'batch', 'cancel', 'login', 'logout', 'stop', 'set',
    'redeem', 'gencode', 'single', 'generate', 'keyinfo',
    'encrypt', 'decrypt', 'keys', 'setbot', 'rembot', 'help',
    'plan', 'terms', 'settings', 'status', 'stats', 'add', 'rem',
    'dl', 'adl', 'myplan', 'genkeys', 'shortener', 'verifyconfig', 'admin', 'adminsettings',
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


async def send_direct(c, m, tcid, ft=None, rtmid=None):
    try:
        if m.video:
            await c.send_video(
                tcid, m.video.file_id, caption=ft,
                duration=m.video.duration, width=m.video.width, height=m.video.height,
                reply_to_message_id=rtmid
            )
        elif m.video_note:
            await c.send_video_note(tcid, m.video_note.file_id, reply_to_message_id=rtmid)
        elif m.voice:
            await c.send_voice(tcid, m.voice.file_id, reply_to_message_id=rtmid)
        elif m.sticker:
            await c.send_sticker(tcid, m.sticker.file_id, reply_to_message_id=rtmid)
        elif m.audio:
            await c.send_audio(
                tcid, m.audio.file_id, caption=ft,
                duration=m.audio.duration, performer=m.audio.performer, title=m.audio.title,
                reply_to_message_id=rtmid
            )
        elif m.photo:
            photo_id = m.photo.file_id if hasattr(m.photo, 'file_id') else m.photo[-1].file_id
            await c.send_photo(tcid, photo_id, caption=ft, reply_to_message_id=rtmid)
        elif m.document:
            await c.send_document(
                tcid, m.document.file_id, caption=ft,
                file_name=m.document.file_name, reply_to_message_id=rtmid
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
        return sanitize(m.document.file_name) if m.document.file_name else f"doc_{ts}"
    if m.photo:
        return f"photo_{ts}.jpg"
    if m.voice:
        return f"voice_{ts}.ogg"
    if m.video_note:
        return f"video_note_{ts}.mp4"
    return f"file_{ts}"


def _extract_zip_safely(zip_path: str, dest_dir: str) -> tuple[list[str], str | None]:
    """Safely extract non-junk, non-empty files from a ZIP archive into dest_dir."""
    if not zipfile.is_zipfile(zip_path):
        return [], "corrupt"

    dest_real = os.path.realpath(dest_dir)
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
        return [], "corrupt"
    except zipfile.BadZipFile:
        return [], "corrupt"
    except Exception:
        return [], "corrupt"

    if not extracted:
        return [], "empty_zip"
    return extracted, None


async def _upload_local_media(
    c,
    tcid: int,
    d: int,
    p,
    file_path: str,
    ft: str | None,
    rtmid: int | None,
    th: str | None,
    *,
    fast_mode: bool,
    workers: int,
    kind: str = "auto",
    audio_meta: dict | None = None,
    step_label: str = "⬆️ **Tumhare paas bhej rahi hoon…**",
) -> str:
    """Upload a local media file using parallel MTProto when eligible, with FloodWait retries."""
    fsize_bytes = os.path.getsize(file_path)
    if fsize_bytes > MAX_BOT_FILE_BYTES:
        try:
            await c.edit_message_text(
                d, p.id, '🙈 **Uff jaan! File 2GB se badi hai — yeh thodi zyada heavy hai baby~**'
            )
        except Exception:
            pass
        return 'Oversize'

    file_ext = os.path.splitext(file_path)[1].lower()
    is_video = kind == "video" or (kind == "auto" and file_ext in VIDEO_EXTENSIONS)
    is_audio = kind == "audio" or (kind == "auto" and file_ext in AUDIO_EXTENSIONS)
    is_photo = kind == "photo" or (kind == "auto" and file_ext in IMAGE_EXTENSIONS and fsize_bytes <= 10 * 1024 * 1024)
    use_parallel_up = fast_mode and fsize_bytes >= MIN_PARALLEL_SIZE and not is_photo

    st = time.time()
    up_args = (c, d, p.id, st, step_label, fast_mode)
    temp_thumb = None

    try:
        if is_video:
            mtd = await get_video_metadata(file_path)
            dur, h, w = mtd['duration'], mtd['height'], mtd['width']
            vid_thumb = th or await screenshot(file_path, dur, d)
            if vid_thumb and vid_thumb != f"{d}.jpg":
                temp_thumb = vid_thumb
            sent_fast = False
            if use_parallel_up:
                try:
                    await _call_with_floodwait(lambda: fast_send_media(
                        c, tcid, file_path, caption=ft, thumb=vid_thumb,
                        attributes=[
                            raw.types.DocumentAttributeVideo(
                                duration=int(dur or 1),
                                w=int(w or 1),
                                h=int(h or 1),
                                supports_streaming=True,
                            )
                        ],
                        reply_to_message_id=rtmid,
                        progress=prog, progress_args=up_args,
                        workers=workers,
                    ))
                    sent_fast = True
                except Exception as fe:
                    print(f"Parallel video upload fallback: {fe}", flush=True)
            if not sent_fast:
                await _call_with_floodwait(lambda: c.send_video(
                    tcid, video=file_path, caption=ft,
                    thumb=vid_thumb, width=w, height=h, duration=dur,
                    progress=prog, progress_args=up_args,
                    reply_to_message_id=rtmid
                ))
        elif kind == "video_note":
            await _call_with_floodwait(lambda: c.send_video_note(
                tcid, video_note=file_path, progress=prog,
                progress_args=up_args, reply_to_message_id=rtmid
            ))
        elif kind == "voice":
            await _call_with_floodwait(lambda: c.send_voice(
                tcid, file_path, caption=ft, progress=prog,
                progress_args=up_args, reply_to_message_id=rtmid
            ))
        elif is_audio:
            sent_fast = False
            meta = audio_meta or {}
            if use_parallel_up:
                try:
                    await _call_with_floodwait(lambda: fast_send_media(
                        c, tcid, file_path, caption=ft, thumb=th,
                        attributes=[
                            raw.types.DocumentAttributeAudio(
                                duration=int(meta.get("duration") or 0),
                                title=meta.get("title"),
                                performer=meta.get("performer"),
                            )
                        ],
                        reply_to_message_id=rtmid,
                        progress=prog, progress_args=up_args,
                        workers=workers,
                    ))
                    sent_fast = True
                except Exception as fe:
                    print(f"Parallel audio upload fallback: {fe}", flush=True)
            if not sent_fast:
                await _call_with_floodwait(lambda: c.send_audio(
                    tcid, audio=file_path, caption=ft, thumb=th,
                    progress=prog, progress_args=up_args,
                    reply_to_message_id=rtmid
                ))
        elif is_photo:
            try:
                await _call_with_floodwait(lambda: c.send_photo(
                    tcid, photo=file_path, caption=ft,
                    progress=prog, progress_args=up_args,
                    reply_to_message_id=rtmid
                ))
            except Exception:
                if kind == "photo":
                    raise
                await _call_with_floodwait(lambda: c.send_document(
                    tcid, document=file_path, caption=ft, thumb=th,
                    progress=prog, progress_args=up_args,
                    reply_to_message_id=rtmid
                ))
        else:
            sent_fast = False
            if use_parallel_up:
                try:
                    await _call_with_floodwait(lambda: fast_send_media(
                        c, tcid, file_path, caption=ft, thumb=th,
                        reply_to_message_id=rtmid,
                        progress=prog, progress_args=up_args,
                        workers=workers,
                        force_document=True,
                    ))
                    sent_fast = True
                except Exception as fe:
                    print(f"Parallel document upload fallback: {fe}", flush=True)
            if not sent_fast:
                await _call_with_floodwait(lambda: c.send_document(
                    tcid, document=file_path, caption=ft, thumb=th,
                    progress=prog, progress_args=up_args,
                    reply_to_message_id=rtmid
                ))
        return 'Done 💋'
    except Exception as e:
        try:
            await c.edit_message_text(d, p.id, f'🥺 Upload failed: `{str(e)[:50]}`')
        except Exception:
            pass
        return 'Failed.'
    finally:
        if temp_thumb and os.path.exists(temp_thumb):
            try:
                os.remove(temp_thumb)
            except Exception:
                pass


async def process_msg(c, u, m, d, lt, uid, i, fast_mode: bool = False, workers: int = 8):
    d = int(d)
    f = None
    extract_dir = None
    p = None
    try:
        cfg_chat = await get_user_data_key(d, 'chat_id', None)
        tcid = d
        rtmid = None
        if cfg_chat:
            cfg_str = str(cfg_chat).strip()
            if '/' in cfg_str:
                parts = cfg_str.split('/', 1)
                tcid = int(parts[0].strip())
                rtmid = int(parts[1].strip()) if parts[1].strip() else None
            else:
                tcid = int(cfg_str)

        if m.media:
            orig_text = m.caption.markdown if m.caption else ''
            proc_text = await process_text_with_rules(d, orig_text)
            user_cap = await get_user_data_key(d, 'caption', '')
            ft = f'{proc_text}\n\n{user_cap}' if proc_text and user_cap else (user_cap or proc_text)
            ft = ft or None

            zip_extract = bool(await get_user_data_key(d, 'zip_extract', False))
            doc_obj = getattr(m, "document", None)
            doc_name = (getattr(doc_obj, "file_name", "") or "").lower()
            doc_mime = (getattr(doc_obj, "mime_type", "") or "").lower()
            is_zip_doc = bool(
                doc_obj is not None
                and (doc_name.endswith(".zip") or doc_mime in {"application/zip", "application/x-zip-compressed"})
            )

            if lt == 'public' and not emp.get(i, False) and not (zip_extract and is_zip_doc):
                sent_ok = await _call_with_floodwait(lambda: send_direct(c, m, tcid, ft, rtmid))
                if sent_ok:
                    return 'Sent directly 💋'

            if m.sticker:
                await _call_with_floodwait(lambda: c.send_sticker(tcid, m.sticker.file_id, reply_to_message_id=rtmid))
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
            file_ext = os.path.splitext(f)[1].lower()
            should_try_zip = zip_extract and (
                file_ext == '.zip' or (doc_obj is not None and zipfile.is_zipfile(f))
            )

            if should_try_zip:
                try:
                    await c.edit_message_text(d, p.id, '📦 __ZIP khol rahi hoon, cutie… thoda wait karo~__ ✨')
                except Exception:
                    pass
                extract_dir = tempfile.mkdtemp(prefix=f"zip_{d}_")
                extracted_files, zip_err = await asyncio.to_thread(_extract_zip_safely, f, extract_dir)
                if not zip_err and extracted_files:
                    uploaded_ok = 0
                    oversize_inner = 0
                    total_inner = len(extracted_files)
                    for idx, inner_path in enumerate(extracted_files, 1):
                        if should_cancel(uid):
                            return 'Cancelled'
                        inner_renamed = await rename_file(inner_path, d, p)
                        try:
                            await c.edit_message_text(
                                d, p.id, f'📦 **ZIP ({idx}/{total_inner})** • ⬆️ __Bhej rahi hoon, jaan~__ 💋'
                            )
                        except Exception:
                            pass
                        res_inner = await _upload_local_media(
                            c,
                            tcid,
                            d,
                            p,
                            inner_renamed,
                            ft,
                            rtmid,
                            th,
                            fast_mode=fast_mode,
                            workers=workers,
                            kind="auto",
                            step_label=f"📦 **ZIP ({idx}/{total_inner})** • ⬆️ **Bhej rahi hoon…**",
                        )
                        if res_inner == 'Oversize':
                            oversize_inner += 1
                        elif 'Done' in res_inner:
                            uploaded_ok += 1
                    if uploaded_ok > 0:
                        return f'Extracted ({uploaded_ok}/{total_inner}) 💋'
                    return 'Oversize' if oversize_inner == total_inner else 'Failed.'

                if zip_err == "encrypted":
                    try:
                        await c.send_message(
                            d, "🔒 __Yeh ZIP password-protected hai jaan — bina password extract nahi ho sakti, isliye direct bhej rahi hoon 😘__"
                        )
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
            if m.video or (m.document and os.path.splitext(f)[1].lower() in VIDEO_EXTENSIONS):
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
            )

        elif m.text:
            proc_text = await process_text_with_rules(d, m.text.markdown)
            user_cap = await get_user_data_key(d, 'caption', '')
            ft = f'{proc_text}\n\n{user_cap}' if proc_text and user_cap else (user_cap or proc_text)
            await _call_with_floodwait(
                lambda: c.send_message(tcid, text=ft or m.text.markdown, reply_to_message_id=rtmid)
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


@X.on_message(filters.command(['batch', 'single']) & filters.private)
async def process_cmd(c, m):
    if not m.from_user:
        return
    uid = m.from_user.id
    cmd = m.command[0]

    tier = await get_user_access_tier(uid)
    settings = await get_bot_settings()
    freemium_limit = settings.get("freemium_limit", 0)

    if tier == "none":
        cfg = await get_shortener_config()
        if cfg.get("enabled"):
            await require_verified_or_prompt(c, m)
            return
        if freemium_limit == 0:
            await m.reply_text(
                "💔 **Aww Cutie, abhi yeh free service band hai~**\n"
                "Owner se VIP subscription leke mere paas aao na 😘"
            )
            return
    elif tier == "freemium" and freemium_limit == 0:
        await m.reply_text(
            "🥺 **Uff Jaan, Freemium batch limit abhi 0 hai~**\n"
            "Admin se limit badhwao ya VIP leke mujhse poora maza lo 😉"
        )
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
        Z[uid].update({'step': 'count', 'cid': i, 'sid': d, 'lt': lt})
        await m.reply_text('💋 **Kitne messages chahiye tumhe, handsome?** Number bhejo na~ 😉')

    elif s == 'start_single':
        i, d, lt = E(m.text)
        if not i or not d:
            await m.reply_text('🙈 **Oops jaan!** Yeh link sahi format mein nahi lag raha~')
            Z.pop(uid, None)
            return

        Z[uid].update({'step': 'process_single', 'cid': i, 'sid': d, 'lt': lt})
        pt = await m.reply_text('💫 __Ek pal ruko cutie, chupke se nikaal rahi hoon…__ 💋')

        ubot = UB.get(uid)
        if not ubot:
            await pt.edit('🙈 Pehle `/setbot` se apna bot add karo, jaan~')
            Z.pop(uid, None)
            return

        uc = await get_uclient(uid, fast_mode=fast_mode, workers=workers)
        if not uc:
            await pt.edit('🔑 **Mere kareeb aao pehle!** Private content ke liye `/login` karo na, baby~')
            Z.pop(uid, None)
            return

        if is_user_active(uid):
            await pt.edit('😉 Pehle se ek kaam chal raha hai, `/stop` karke ruko ya wait karo na~')
            Z.pop(uid, None)
            return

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

    elif s == 'count':
        if not m.text.strip().isdigit():
            await m.reply_text('🙈 **Arre cutie, koi valid number toh bhejo na~**')
            return

        count = int(m.text.strip())
        if count <= 0:
            await m.reply_text('😉 **0 se bada number bhejo na, jaan~**')
            return

        maxlimit = int(settings.get(f"{tier_key}_limit", 500 if is_prem else 0))
        if count > maxlimit:
            tier_label = "Premium" if is_prem else "Freemium"
            await m.reply_text(f'🙈 **Itni bechaini?** Tumhari {tier_label} limit sirf `{maxlimit}` hai, cutie~')
            return

        Z[uid].update({'step': 'process', 'did': m.chat.id, 'num': count})
        i, start_id, n, lt = Z[uid]['cid'], Z[uid]['sid'], Z[uid]['num'], Z[uid]['lt']
        success = 0
        empty_count = 0
        unsupported_count = 0
        oversize_count = 0
        failed_count = 0
        cancelled = False
        batch_delay = float(settings.get(f"{tier_key}_delay", 0.5 if is_prem else 10.0))
        mode_badge = f"⚡ Turbo ({workers}x)" if fast_mode else ("Premium 💎" if is_prem else "Freemium 🌸")

        def _format_breakdown() -> str:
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

        pt = await m.reply_text(
            f'🌸 **LEO EXTRACTOR** • `{mode_badge}`\n'
            f'┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n'
            f'💋 __Chalo jaan, `{n}` messages ki pyaari si batch shuru kar rahi hoon…__'
        )
        uc = await get_uclient(uid, fast_mode=fast_mode, workers=workers)
        ubot = UB.get(uid)

        if not uc or not ubot:
            await pt.edit('🔑 **Cutie, setup adhoora hai!** Pehle `/login` aur `/setbot` dono kar lo na~')
            Z.pop(uid, None)
            return

        if is_user_active(uid):
            await pt.edit('😉 Ek task pehle se chal raha hai, jaan~')
            Z.pop(uid, None)
            return

        await add_active_batch(uid, {
            "total": n,
            "current": 0,
            "success": 0,
            "cancel_requested": False,
            "progress_message_id": pt.id,
        })

        try:
            for j in range(n):
                if should_cancel(uid):
                    cancelled = True
                    await pt.edit(
                        f'🛑 **Batch Rok Diya, Jaan~** (`{mode_badge}`)\n'
                        f'┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n'
                        f'📦 **Progress:** `{j}/{n}`  •  💖 **Saved:** `{success}`\n'
                        f'{_format_breakdown()}'
                    )
                    break

                await update_batch_progress(uid, j + 1, success)
                try:
                    await pt.edit(
                        f'🌸 **LEO EXTRACTOR** • `{mode_badge}`\n'
                        f'┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n'
                        f'📦 **Batch:** `{j + 1}/{n}`  •  💖 **Saved:** `{success}`\n'
                        f'{_format_breakdown()}'
                        f'> __Sirf tumhare liye mehnat kar rahi hoon, cutie~__ 😘'
                    )
                except Exception:
                    pass

                mid = int(start_id) + j
                try:
                    msg = await get_msg(ubot, uc, i, mid, lt, fast_mode=fast_mode)
                    if msg:
                        res = await process_msg(
                            ubot, uc, msg, m.chat.id, lt, uid, i, fast_mode=fast_mode, workers=workers
                        )
                        if res == 'Cancelled':
                            cancelled = True
                            await pt.edit(
                                f'🛑 **Batch Rok Diya, Jaan~** (`{mode_badge}`)\n'
                                f'┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n'
                                f'📦 **Progress:** `{j + 1}/{n}`  •  💖 **Saved:** `{success}`\n'
                                f'{_format_breakdown()}'
                            )
                            break
                        if 'Done' in res or 'Copied' in res or 'Sent' in res or 'Extracted' in res:
                            success += 1
                        elif res == 'Unsupported message.':
                            unsupported_count += 1
                        elif res == 'Oversize':
                            oversize_count += 1
                        else:
                            failed_count += 1
                    else:
                        empty_count += 1
                except Exception as e:
                    failed_count += 1
                    try:
                        await pt.edit(f'🥺 `{j + 1}/{n}`: Error - `{str(e)[:30]}`')
                    except Exception:
                        pass

                if j + 1 < n:
                    await asyncio.sleep(batch_delay)

            if not cancelled:
                await m.reply_text(
                    f'💋 **Lo Jaan, Tumhara Saara Kaam Ho Gaya!** ✨\n'
                    f'┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n'
                    f'🎫 **Mode:** `{mode_badge}`\n'
                    f'💖 **Saved:** `{success}/{n}`\n'
                    f'{_format_breakdown()}\n'
                    f'__Kaisa laga mera jaadu? Aur chahiye toh bas bolo, handsome~__ 😘'
                )
        finally:
            await remove_active_batch(uid)
            Z.pop(uid, None)
