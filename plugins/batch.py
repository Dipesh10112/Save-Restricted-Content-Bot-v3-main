# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

import os
import re
import time
import asyncio
import json
from typing import Dict, Any, Optional
from pyrogram import Client, filters
from config import API_ID, API_HASH, LOG_GROUP, STRING, FREEMIUM_LIMIT, PREMIUM_LIMIT
from utils.func import get_user_data, screenshot, thumbnail, get_video_metadata
from utils.func import get_shortener_config, get_user_data_key, process_text_with_rules, is_premium_user, E
from shared_client import app as X
from plugins.settings import rename_file, active_conversations as settings_convs
from plugins.shortener import require_verified_or_prompt
from plugins.start import subscribe as sub
from utils.custom_filters import login_in_progress
from utils.encrypt import dcs


Y = None if not STRING else __import__('shared_client').userbot
Z, P, UB, UC, emp = {}, {}, {}, {}, {}

ACTIVE_USERS: Dict[str, Any] = {}
ACTIVE_USERS_FILE = "active_users.json"

VIDEO_EXTENSIONS = {'.mp4', '.avi', '.mkv', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.3gp', '.ogv'}
AUDIO_EXTENSIONS = {'.mp3', '.wav', '.flac', '.aac', '.ogg', '.wma', '.m4a', '.opus', '.aiff', '.ac3'}

IGNORED_COMMANDS = [
    'start', 'batch', 'cancel', 'login', 'logout', 'stop', 'set',
    'redeem', 'gencode', 'single', 'generate', 'keyinfo',
    'encrypt', 'decrypt', 'keys', 'setbot', 'rembot', 'help',
    'plan', 'terms', 'settings', 'status', 'stats', 'add', 'rem',
    'dl', 'adl', 'myplan', 'genkeys', 'shortener', 'verifyconfig',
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


async def get_msg(c, u, i, d, lt):
    try:
        if lt == 'public':
            try:
                if str(i).lower().endswith('bot'):
                    if not u:
                        return None
                    xm = await u.get_messages(i, d)
                    if xm and not getattr(xm, "empty", False):
                        emp[i] = True
                        return xm
                    return None

                if not emp.get(i, False):
                    try:
                        xm = await c.get_messages(i, d)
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
                    chat = await u.get_chat(f"@{i}")
                    xm = await u.get_messages(chat.id, d)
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

                for candidate in (chat_id_100, chat_id_dash):
                    try:
                        result = await u.get_messages(candidate, d)
                        if result and not getattr(result, "empty", False):
                            return result
                    except Exception:
                        pass

                try:
                    async for _ in u.get_dialogs(limit=200):
                        pass
                    result = await u.get_messages(i, d)
                    if result and not getattr(result, "empty", False):
                        return result
                except Exception:
                    pass

                return None
            except Exception as e:
                print(f'Private channel error: {e}')
                return None
    except Exception as e:
        print(f'Error fetching message: {e}')
        return None


async def get_ubot(uid):
    bt = await get_user_data_key(uid, "bot_token", None)
    if not bt:
        return None
    if uid in UB:
        return UB.get(uid)
    try:
        bot = Client(f"user_{uid}", bot_token=bt, api_id=API_ID, api_hash=API_HASH)
        await bot.start()
        UB[uid] = bot
        return bot
    except Exception as e:
        print(f"Error starting bot for user {uid}: {e}")
        return None


async def get_uclient(uid):
    ud = await get_user_data(uid)
    ubot = UB.get(uid)
    cl = UC.get(uid)
    if cl:
        return cl
    if not ud:
        return ubot if ubot else Y
    xxx = ud.get('session_string')
    if xxx:
        try:
            ss = dcs(xxx)
            gg = Client(
                f'{uid}_client',
                api_id=API_ID,
                api_hash=API_HASH,
                device_model="v3saver",
                session_string=ss,
            )
            await gg.start()
            await upd_dlg(gg)
            UC[uid] = gg
            return gg
        except Exception as e:
            print(f'User client error: {e}')
            return ubot if ubot else Y
    return Y


async def prog(c, t, C, h, m, st):
    global P
    if not t or t <= 0:
        return
    p = (c / t) * 100
    interval = 10 if t >= 100 * 1024 * 1024 else 20 if t >= 50 * 1024 * 1024 else 30 if t >= 10 * 1024 * 1024 else 50
    step = int(p // interval) * interval
    if m not in P or P[m] != step or p >= 100:
        P[m] = step
        c_mb = c / (1024 * 1024)
        t_mb = t / (1024 * 1024)
        filled = max(0, min(10, int(p / 10)))
        bar = '🟢' * filled + '🔴' * (10 - filled)
        elapsed = max(time.time() - st, 0.001)
        speed = c / elapsed / (1024 * 1024)
        remaining_bytes = max(0, t - c)
        eta_sec = remaining_bytes / (speed * 1024 * 1024) if speed > 0 else 0
        eta = time.strftime('%M:%S', time.gmtime(eta_sec))
        try:
            await C.edit_message_text(
                h,
                m,
                f"__**Pyro Handler...**__\n\n{bar}\n\n"
                f"⚡**__Completed__**: {c_mb:.2f} MB / {t_mb:.2f} MB\n"
                f"📊 **__Done__**: {p:.2f}%\n"
                f"🚀 **__Speed__**: {speed:.2f} MB/s\n"
                f"⏳ **__ETA__**: {eta}\n\n"
                f"**__Powered by Team SPY__**"
            )
        except Exception:
            pass
        if p >= 100:
            P.pop(m, None)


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


async def _send_large_file(client_y, c, m, f, tcid, ft, rtmid, d, p_id, st, file_ext):
    user_thumb = thumbnail(d)
    temp_thumb = None
    try:
        is_video = bool(m.video or (m.document and file_ext in VIDEO_EXTENSIONS))
        is_audio = bool(m.audio or (m.document and file_ext in AUDIO_EXTENSIONS))
        if is_video:
            mtd = await get_video_metadata(f)
            dur, h, w = mtd['duration'], mtd['height'], mtd['width']
            th = user_thumb or await screenshot(f, dur, d)
            if th and th != f"{d}.jpg":
                temp_thumb = th
            sent = await client_y.send_video(
                LOG_GROUP, f, thumb=th, duration=dur, height=h, width=w,
                caption=ft or None, progress=prog, progress_args=(c, d, p_id, st)
            )
        elif m.video_note:
            sent = await client_y.send_video_note(
                LOG_GROUP, f, progress=prog, progress_args=(c, d, p_id, st)
            )
        elif m.voice:
            sent = await client_y.send_voice(
                LOG_GROUP, f, caption=ft or None, progress=prog, progress_args=(c, d, p_id, st)
            )
        elif is_audio:
            sent = await client_y.send_audio(
                LOG_GROUP, f, thumb=user_thumb, caption=ft or None,
                progress=prog, progress_args=(c, d, p_id, st)
            )
        elif m.photo:
            sent = await client_y.send_photo(
                LOG_GROUP, f, caption=ft or None, progress=prog, progress_args=(c, d, p_id, st)
            )
        else:
            sent = await client_y.send_document(
                LOG_GROUP, f, thumb=user_thumb, caption=ft or None,
                progress=prog, progress_args=(c, d, p_id, st)
            )

        await c.copy_message(tcid, LOG_GROUP, sent.id, reply_to_message_id=rtmid)
        return 'Done (Large file).'
    finally:
        if temp_thumb and os.path.exists(temp_thumb):
            os.remove(temp_thumb)


async def process_msg(c, u, m, d, lt, uid, i):
    d = int(d)
    f = None
    temp_thumb = None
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

            if lt == 'public' and not emp.get(i, False):
                sent_ok = await send_direct(c, m, tcid, ft, rtmid)
                if sent_ok:
                    return 'Sent directly.'

            if m.sticker:
                await c.send_sticker(tcid, m.sticker.file_id, reply_to_message_id=rtmid)
                return 'Sent.'

            st = time.time()
            p = await c.send_message(d, 'Downloading...')

            c_name = _build_download_name(m)
            f = await u.download_media(m, file_name=c_name, progress=prog, progress_args=(c, d, p.id, st))

            if not f:
                await c.edit_message_text(d, p.id, 'Failed.')
                return 'Failed.'

            await c.edit_message_text(d, p.id, 'Renaming...')
            if (
                (m.video and m.video.file_name) or
                (m.audio and m.audio.file_name) or
                (m.document and m.document.file_name)
            ):
                f = await rename_file(f, d, p)

            fsize_gb = os.path.getsize(f) / (1024 * 1024 * 1024)
            file_ext = os.path.splitext(f)[1].lower()
            th = thumbnail(d)

            if fsize_gb > 2 and Y:
                if not LOG_GROUP:
                    await c.edit_message_text(d, p.id, 'LOG_GROUP is not configured for >2GB uploads.')
                    return 'Failed.'
                st = time.time()
                await c.edit_message_text(d, p.id, 'File is larger than 2GB. Using alternative method...')
                await upd_dlg(Y)
                return await _send_large_file(Y, c, m, f, tcid, ft, rtmid, d, p.id, st, file_ext)

            await c.edit_message_text(d, p.id, 'Uploading...')
            st = time.time()

            try:
                if m.video or (m.document and file_ext in VIDEO_EXTENSIONS):
                    mtd = await get_video_metadata(f)
                    dur, h, w = mtd['duration'], mtd['height'], mtd['width']
                    vid_thumb = th or await screenshot(f, dur, d)
                    if vid_thumb and vid_thumb != f"{d}.jpg":
                        temp_thumb = vid_thumb
                    await c.send_video(
                        tcid, video=f, caption=ft,
                        thumb=vid_thumb, width=w, height=h, duration=dur,
                        progress=prog, progress_args=(c, d, p.id, st),
                        reply_to_message_id=rtmid
                    )
                elif m.video_note:
                    await c.send_video_note(
                        tcid, video_note=f, progress=prog,
                        progress_args=(c, d, p.id, st), reply_to_message_id=rtmid
                    )
                elif m.voice:
                    await c.send_voice(
                        tcid, f, caption=ft, progress=prog,
                        progress_args=(c, d, p.id, st), reply_to_message_id=rtmid
                    )
                elif m.audio or (m.document and file_ext in AUDIO_EXTENSIONS):
                    await c.send_audio(
                        tcid, audio=f, caption=ft, thumb=th,
                        progress=prog, progress_args=(c, d, p.id, st),
                        reply_to_message_id=rtmid
                    )
                elif m.photo:
                    await c.send_photo(
                        tcid, photo=f, caption=ft,
                        progress=prog, progress_args=(c, d, p.id, st),
                        reply_to_message_id=rtmid
                    )
                else:
                    await c.send_document(
                        tcid, document=f, caption=ft, thumb=th,
                        progress=prog, progress_args=(c, d, p.id, st),
                        reply_to_message_id=rtmid
                    )
            except Exception as e:
                try:
                    await c.edit_message_text(d, p.id, f'Upload failed: {str(e)[:50]}')
                except Exception:
                    pass
                return 'Failed.'

            return 'Done.'

        elif m.text:
            proc_text = await process_text_with_rules(d, m.text.markdown)
            user_cap = await get_user_data_key(d, 'caption', '')
            ft = f'{proc_text}\n\n{user_cap}' if proc_text and user_cap else (user_cap or proc_text)
            await c.send_message(tcid, text=ft or m.text.markdown, reply_to_message_id=rtmid)
            return 'Sent.'

        return 'Unsupported message.'
    except Exception as e:
        return f'Error: {str(e)[:50]}'
    finally:
        if f and os.path.exists(f):
            try:
                os.remove(f)
            except Exception:
                pass
        if temp_thumb and os.path.exists(temp_thumb):
            try:
                os.remove(temp_thumb)
            except Exception:
                pass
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

    if not await is_premium_user(uid):
        cfg = await get_shortener_config()
        if cfg.get("enabled"):
            await require_verified_or_prompt(c, m)
            return
        if FREEMIUM_LIMIT == 0:
            await m.reply_text("This bot does not provide free services, get a subscription from OWNER.")
            return

    if await sub(c, m) == 1:
        return
    pro = await m.reply_text('Doing some checks hold on...')

    if is_user_active(uid):
        await pro.edit('You have an active task. Use /stop to cancel it.')
        return

    ubot = await get_ubot(uid)
    if not ubot:
        await pro.edit('Add your bot with /setbot first.')
        return

    Z[uid] = {'step': 'start' if cmd == 'batch' else 'start_single'}
    await pro.edit(f'Send {"start link..." if cmd == "batch" else "link you want to process"}.')


@X.on_message(filters.command(['cancel', 'stop']) & filters.private)
async def cancel_cmd(c, m):
    if not m.from_user:
        return
    uid = m.from_user.id
    cmd = m.command[0].lower()

    if is_user_active(uid):
        if await request_batch_cancel(uid):
            await m.reply_text('Cancellation requested. The current batch will stop after the current download completes.')
        else:
            await m.reply_text('Failed to request cancellation. Please try again.')
        return

    if uid in Z:
        Z.pop(uid, None)
        await m.reply_text('✅ Pending batch/single operation cancelled.')
        return

    if cmd == 'cancel' and uid in settings_convs:
        return

    await m.reply_text('No active batch process found.')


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
    x = await get_ubot(uid)
    if not x:
        await m.reply_text("Add your bot with `/setbot token` first.")
        Z.pop(uid, None)
        return

    if s == 'start':
        i, d, lt = E(m.text)
        if not i or not d:
            await m.reply_text('Invalid link format.')
            Z.pop(uid, None)
            return
        Z[uid].update({'step': 'count', 'cid': i, 'sid': d, 'lt': lt})
        await m.reply_text('How many messages?')

    elif s == 'start_single':
        i, d, lt = E(m.text)
        if not i or not d:
            await m.reply_text('Invalid link format.')
            Z.pop(uid, None)
            return

        Z[uid].update({'step': 'process_single', 'cid': i, 'sid': d, 'lt': lt})
        pt = await m.reply_text('Processing...')

        ubot = UB.get(uid)
        if not ubot:
            await pt.edit('Add bot with /setbot first.')
            Z.pop(uid, None)
            return

        uc = await get_uclient(uid)
        if not uc:
            await pt.edit('Cannot proceed without user client. Use /login first.')
            Z.pop(uid, None)
            return

        if is_user_active(uid):
            await pt.edit('Active task exists. Use /stop first.')
            Z.pop(uid, None)
            return

        try:
            msg = await get_msg(ubot, uc, i, d, lt)
            if msg:
                res = await process_msg(ubot, uc, msg, m.chat.id, lt, uid, i)
                await pt.edit(f'1/1: {res}')
            else:
                await pt.edit('Message not found.')
        except Exception as e:
            await pt.edit(f'Error: {str(e)[:50]}')
        finally:
            Z.pop(uid, None)

    elif s == 'count':
        if not m.text.strip().isdigit():
            await m.reply_text('Enter a valid number.')
            return

        count = int(m.text.strip())
        if count <= 0:
            await m.reply_text('Enter a number greater than 0.')
            return

        maxlimit = PREMIUM_LIMIT if await is_premium_user(uid) else FREEMIUM_LIMIT
        if count > maxlimit:
            await m.reply_text(f'Maximum limit is {maxlimit}.')
            return

        Z[uid].update({'step': 'process', 'did': m.chat.id, 'num': count})
        i, start_id, n, lt = Z[uid]['cid'], Z[uid]['sid'], Z[uid]['num'], Z[uid]['lt']
        success = 0
        cancelled = False

        pt = await m.reply_text('Processing batch...')
        uc = await get_uclient(uid)
        ubot = UB.get(uid)

        if not uc or not ubot:
            await pt.edit('Missing client setup. Use /login and /setbot first.')
            Z.pop(uid, None)
            return

        if is_user_active(uid):
            await pt.edit('Active task exists.')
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
                    await pt.edit(f'Cancelled at {j}/{n}. Success: {success}')
                    break

                await update_batch_progress(uid, j + 1, success)
                try:
                    await pt.edit(f'Processing {j + 1}/{n}... (Success: {success})')
                except Exception:
                    pass

                mid = int(start_id) + j
                try:
                    msg = await get_msg(ubot, uc, i, mid, lt)
                    if msg:
                        res = await process_msg(ubot, uc, msg, m.chat.id, lt, uid, i)
                        if 'Done' in res or 'Copied' in res or 'Sent' in res:
                            success += 1
                except Exception as e:
                    try:
                        await pt.edit(f'{j + 1}/{n}: Error - {str(e)[:30]}')
                    except Exception:
                        pass

                if j + 1 < n:
                    await asyncio.sleep(10)

            if not cancelled:
                await m.reply_text(f'Batch Completed ✅ Success: {success}/{n}')
        finally:
            await remove_active_batch(uid)
            Z.pop(uid, None)



