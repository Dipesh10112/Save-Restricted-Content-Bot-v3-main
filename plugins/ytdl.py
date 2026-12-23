# ---------------------------------------------------
# File Name: ytdl.py (pure code)
# Description: A Pyrogram/Telethon plugin for downloading yt and other sites videos/audio
#              and uploading them back to Telegram.
# Author: Gagan
# GitHub: https://github.com/devgaganin/
# Telegram: https://t.me/team_spy_pro
# YouTube: https://youtube.com/@dev_gagan
# Created: 2025-01-11
# License: MIT License
# ---------------------------------------------------

import yt_dlp
import os
import tempfile
import time
import asyncio
import random
import string
import requests
import logging
import math
import aiohttp
import aiofiles
from concurrent.futures import ThreadPoolExecutor
from shared_client import client, app
from telethon import events
from telethon.tl.types import DocumentAttributeVideo
from utils.func import get_bot_settings, get_shortener_config, get_user_access_tier, get_video_metadata, screenshot
from utils.shortener import build_telethon_verification_prompt
from utils.fast_transfer import MIN_PARALLEL_SIZE, fast_send_media
from utils.ui import send_styled_message
from devgagantools import fast_upload
from mutagen.id3 import ID3, TIT2, TPE1, COMM, APIC
from mutagen.mp3 import MP3

logger = logging.getLogger(__name__)

thread_pool = ThreadPoolExecutor(max_workers=4)
ongoing_downloads = {}
user_progress = {}
_pyro_progress_last = {}


def d_thumbnail(thumbnail_url, save_path):
    try:
        response = requests.get(thumbnail_url, stream=True, timeout=15)
        response.raise_for_status()
        with open(save_path, 'wb') as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
        return save_path
    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to download thumbnail: {e}")
        return None


async def download_thumbnail_async(url, path):
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.get(url) as response:
                if response.status == 200:
                    data = await response.read()
                    async with aiofiles.open(path, 'wb') as f:
                        await f.write(data)
                    return path
    except Exception as e:
        logger.error(f"Failed to download thumbnail asynchronously: {e}")
    return None


async def extract_audio_async(ydl_opts, url):
    def sync_extract():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(url, download=True)
    return await asyncio.get_running_loop().run_in_executor(thread_pool, sync_extract)


def get_random_string(length=7):
    characters = string.ascii_letters + string.digits
    return ''.join(random.choice(characters) for _ in range(length))


async def process_audio(client, event, url):
    thumbnail_path = None

    random_filename = f"leo_extractor_{event.sender_id}_{get_random_string(5)}"
    download_path = f"{random_filename}.mp3"

    ydl_opts = {
        'format': 'bestaudio/best',
        'outtmpl': f"{random_filename}.%(ext)s",
        'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': '192'}],
        'concurrent_fragment_downloads': 8,
        'quiet': True,
        'noplaylist': True,
    }
    prog = None
    progress_message = await event.reply("🎵 __Tumhare liye sweet sa audio nikaal rahi hoon, jaan~__ 💋")

    try:
        info_dict = await extract_audio_async(ydl_opts, url)
        title = info_dict.get('title', 'Extracted Audio')

        await progress_message.edit("✨ __Pyaar se metadata saja rahi hoon, cutie~__")

        if os.path.exists(download_path):
            thumbnail_url = info_dict.get('thumbnail')
            thumb_bytes = None
            if thumbnail_url:
                thumbnail_path = os.path.join(tempfile.gettempdir(), f"thumb_{event.sender_id}_{get_random_string()}.jpg")
                downloaded = await download_thumbnail_async(thumbnail_url, thumbnail_path)
                if downloaded and os.path.exists(downloaded):
                    async with aiofiles.open(downloaded, 'rb') as img:
                        thumb_bytes = await img.read()

            def edit_metadata():
                audio_file = MP3(download_path, ID3=ID3)
                try:
                    audio_file.add_tags()
                except Exception:
                    pass
                audio_file.tags["TIT2"] = TIT2(encoding=3, text=title)
                audio_file.tags["TPE1"] = TPE1(encoding=3, text="LEO EXTRACTOR")
                audio_file.tags["COMM"] = COMM(encoding=3, lang="eng", desc="Comment", text="Processed by LEO EXTRACTOR")
                if thumb_bytes:
                    audio_file.tags["APIC"] = APIC(
                        encoding=3, mime='image/jpeg', type=3, desc='Cover', data=thumb_bytes
                    )
                audio_file.save()

            await asyncio.to_thread(edit_metadata)

        chat_id = event.chat_id
        if os.path.exists(download_path):
            await progress_message.delete()
            prog = await client.send_message(chat_id, "💋 __Bas ab tumhe bhej rahi hoon, baby~__")
            uploaded = await fast_upload(
                client, download_path,
                reply=prog,
                name=None,
                progress_bar_function=lambda done, total: progress_callback(done, total, chat_id)
            )
            await client.send_file(
                chat_id,
                uploaded,
                caption=f"🎵 **{title}**\n\n💋 __Sirf tumhare liye laayi hoon, jaan~ 🌸__",
            )
            if prog:
                await prog.delete()
        else:
            await event.reply("🥺 __Oops jaan, audio file download ke baad mili hi nahi!__")

    except Exception as e:
        logger.exception("Error during audio extraction or upload")
        await event.reply(f"🥺 **Error aa gaya, baby:** `{e}`")
    finally:
        if os.path.exists(download_path):
            os.remove(download_path)
        if thumbnail_path and os.path.exists(thumbnail_path):
            os.remove(thumbnail_path)


async def _check_ytdl_access(event) -> bool:
    user_id = event.sender_id
    tier = await get_user_access_tier(user_id)
    if tier == "owner":
        return True
    if tier == "none":
        cfg = await get_shortener_config()
        if cfg.get("enabled"):
            sender = await event.get_sender()
            uname = getattr(sender, "first_name", None) or "Cutie"
            txt, rows = await build_telethon_verification_prompt(app, user_id, user_name=uname)
            await send_styled_message(
                event.chat_id,
                txt,
                rows=rows,
                parse_mode="HTML",
                reply_to_message_id=event.id,
                telethon_event=event,
            )
            return False
        settings = await get_bot_settings()
        if not settings.get("freemium_ytdl", True):
            await event.reply("💔 **Aww jaan!** Freemium users ke liye `/dl` aur `/adl` abhi band hai~ VIP le lo na 😘")
            return False
        return True
    settings = await get_bot_settings()
    key = "premium_ytdl" if tier == "premium" else "freemium_ytdl"
    if not settings.get(key, True):
        tier_lbl = "Premium" if tier == "premium" else "Freemium"
        await event.reply(f"💔 **Aww cutie!** `{tier_lbl}` users ke liye `/dl` aur `/adl` abhi band hai~")
        return False
    return True


@client.on(events.NewMessage(pattern=r'^/adl(?:@\w+)?(?:\s|$)'))
async def adl_handler(event):
    user_id = event.sender_id
    if not await _check_ytdl_access(event):
        return
    if user_id in ongoing_downloads:
        await event.reply("😉 **Sabr rakho handsome!** Tumhara ek download pehle se chal raha hai~")
        return

    parts = (event.message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await event.reply("💋 **Cutie, link toh do!**\nUse: `/adl <video-link>`")
        return

    url = parts[1].strip().split()[0]
    ongoing_downloads[user_id] = True

    try:
        await process_audio(client, event, url)
    except Exception as e:
        await event.reply(f"🥺 **Error aa gaya, jaan:** `{e}`")
    finally:
        ongoing_downloads.pop(user_id, None)


def _extract_info_sync(url, ydl_opts):
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(url, download=False)


async def fetch_video_info(url, ydl_opts, progress_message, check_duration_and_size):
    info_dict = await asyncio.get_running_loop().run_in_executor(
        thread_pool, _extract_info_sync, url, ydl_opts
    )

    if check_duration_and_size:
        duration = info_dict.get('duration', 0)
        if duration and duration > 3 * 3600:
            await progress_message.edit("🙈 **Uff jaan! Yeh video 3 ghante se bhi lambi hai — itna wait nahi kar sakti baby~**")
            return None

        estimated_size = info_dict.get('filesize_approx', 0)
        if estimated_size and estimated_size > 2 * 1024 * 1024 * 1024:
            await progress_message.edit("🙈 **Aww cutie! Video 2GB se badi hai — thodi chhoti video bhejo na~**")
            return None

    return info_dict


def download_video(url, ydl_opts):
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])


@client.on(events.NewMessage(pattern=r'^/dl(?:@\w+)?(?:\s|$)'))
async def dl_handler(event):
    user_id = event.sender_id
    if not await _check_ytdl_access(event):
        return

    if user_id in ongoing_downloads:
        await event.reply("😉 **Itni bechaini, jaan?** Tumhara ek download pehle se chal raha hai~")
        return

    parts = (event.message.text or "").split(maxsplit=1)
    if len(parts) < 2:
        await event.reply("💋 **Cutie, video link toh bhejo!**\nUse: `/dl <video-link>`")
        return

    url = parts[1].strip().split()[0]
    ongoing_downloads[user_id] = True

    try:
        is_youtube = "youtube.com" in url or "youtu.be" in url
        await process_video(client, event, url, check_duration_and_size=is_youtube)
    except Exception as e:
        await event.reply(f"🥺 **Error aa gaya, jaan:** `{e}`")
    finally:
        ongoing_downloads.pop(user_id, None)


def progress_callback(done, total, user_id):
    if not total or total <= 0:
        return ""

    now = time.time()
    if user_id not in user_progress:
        user_progress[user_id] = {
            'previous_done': 0,
            'previous_time': now,
        }

    user_data = user_progress[user_id]
    percent = (done / total) * 100
    completed_blocks = max(0, min(10, int(percent // 10)))
    progress_bar_str = "💖" * completed_blocks + "🤍" * (10 - completed_blocks)

    done_mb = done / (1024 * 1024)
    total_mb = total / (1024 * 1024)

    delta_done = max(0, done - user_data['previous_done'])
    elapsed_time = now - user_data['previous_time']

    speed_bps = 0
    speed_mbs = 0
    if elapsed_time > 0:
        speed_bps = delta_done / elapsed_time
        speed_mbs = speed_bps / (1024 * 1024)

    remaining_time = (max(0, total - done) / speed_bps) if speed_bps > 0 else 0
    eta_str = time.strftime('%M:%S', time.gmtime(remaining_time))

    final = (
        f"🌸 **LEO EXTRACTOR 💋**\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"⬆️ **Tumhare paas bhej rahi hoon…**\n"
        f"{progress_bar_str} **{percent:.1f}%**\n\n"
        f"📦 **Size:** `{done_mb:.2f} MB / {total_mb:.2f} MB`\n"
        f"🚀 **Speed:** `{speed_mbs:.2f} MB/s`\n"
        f"⏱ **ETA:** `{eta_str}`\n"
        f"> __Bas aa gayi main, jaan~__ 😘"
    )

    if done >= total:
        user_progress.pop(user_id, None)
    else:
        user_data['previous_done'] = done
        user_data['previous_time'] = now

    return final


async def process_video(client, event, url, check_duration_and_size=False):
    logger.info(f"Received link: {url}")

    random_filename = get_random_string() + ".mp4"
    download_path = os.path.abspath(random_filename)
    logger.info(f"Generated random download path: {download_path}")

    thumbnail_file = None
    temp_screenshot = None
    metadata = {'width': None, 'height': None, 'duration': None, 'thumbnail': None}

    ydl_opts = {
        'outtmpl': download_path,
        'format': 'best',
        'merge_output_format': 'mp4',
        'concurrent_fragment_downloads': 8,
        'quiet': True,
    }
    prog = None
    progress_message = await event.reply("🎬 __Ek second jaan, tumhari video nikaal rahi hoon~__ 💋")
    logger.info("Starting the download process...")
    try:
        info_dict = await fetch_video_info(url, ydl_opts, progress_message, check_duration_and_size)
        if not info_dict:
            return

        await asyncio.to_thread(download_video, url, ydl_opts)
        if not os.path.exists(download_path):
            await event.reply("🥺 __Oops baby, video download ke baad mili hi nahi!__")
            return

        title = info_dict.get('title', 'LEO EXTRACTOR')
        k = await get_video_metadata(download_path)
        metadata['width'] = info_dict.get('width') or k['width']
        metadata['height'] = info_dict.get('height') or k['height']
        metadata['duration'] = int(info_dict.get('duration') or 0) or k['duration']
        thumbnail_url = info_dict.get('thumbnail', None)
        THUMB = None

        if thumbnail_url:
            candidate_thumb = os.path.join(tempfile.gettempdir(), get_random_string() + ".jpg")
            downloaded_thumb = await asyncio.to_thread(d_thumbnail, thumbnail_url, candidate_thumb)
            if downloaded_thumb and os.path.exists(downloaded_thumb):
                thumbnail_file = downloaded_thumb
                THUMB = downloaded_thumb
                logger.info(f"Thumbnail saved at: {downloaded_thumb}")

        if not THUMB:
            generated_thumb = await screenshot(download_path, metadata['duration'], event.sender_id)
            if generated_thumb:
                THUMB = generated_thumb
                if generated_thumb != f"{event.sender_id}.jpg":
                    temp_screenshot = generated_thumb

        chat_id = event.chat_id
        SIZE = 2 * 1024 * 1024 * 1024
        caption = f"{title}"

        if os.path.getsize(download_path) > SIZE:
            await progress_message.delete()
            prog = await client.send_message(chat_id, "✨ __Video thodi badi hai baby, cute parts mein split karke bhej rahi hoon~__ 💋")
            await split_and_upload_file(app, chat_id, download_path, caption)
            if prog:
                await prog.delete()
            return

        await progress_message.delete()
        prog = await client.send_message(chat_id, "💋 __Bas ab tumhe bhejne ke liye ready ho rahi hoon, jaan~__")
        uploaded = await fast_upload(
            client, download_path,
            reply=prog,
            progress_bar_function=lambda done, total: progress_callback(done, total, chat_id)
        )
        await client.send_file(
            event.chat_id,
            uploaded,
            caption=f"🎬 **{title}**\n\n💋 __Sirf tumhare liye laayi hoon, handsome~ 🌸__",
            attributes=[
                DocumentAttributeVideo(
                    duration=metadata['duration'],
                    w=metadata['width'],
                    h=metadata['height'],
                    supports_streaming=True
                )
            ],
            thumb=THUMB if THUMB and os.path.exists(THUMB) else None
        )
        if prog:
            await prog.delete()
    except Exception as e:
        logger.exception("An error occurred during download or upload.")
        await event.reply(f"🥺 **Error aa gaya, baby:** `{e}`")
    finally:
        if os.path.exists(download_path):
            os.remove(download_path)
        if thumbnail_file and os.path.exists(thumbnail_file):
            os.remove(thumbnail_file)
        if temp_screenshot and os.path.exists(temp_screenshot):
            os.remove(temp_screenshot)


async def split_and_upload_file(app, sender, file_path, caption):
    if not os.path.exists(file_path):
        await app.send_message(sender, "🥺 File nahi mili, jaan!")
        return

    file_size = os.path.getsize(file_path)
    start = await app.send_message(sender, f"✨ File size: `{file_size / (1024 * 1024):.2f} MB`")
    PART_SIZE = int(1.9 * 1024 * 1024 * 1024)

    part_number = 0
    async with aiofiles.open(file_path, mode="rb") as f:
        while True:
            chunk = await f.read(PART_SIZE)
            if not chunk:
                break

            base_name, file_ext = os.path.splitext(file_path)
            part_file = f"{base_name}.part{str(part_number).zfill(3)}{file_ext}"

            try:
                async with aiofiles.open(part_file, mode="wb") as part_f:
                    await part_f.write(chunk)

                edit = await app.send_message(sender, f"💋 Part {part_number + 1} bhej rahi hoon, cutie~")
                part_caption = f"🎬 **{caption}**\n\n📦 **Part:** `{part_number + 1}` • 💋 __LEO EXTRACTOR__"
                sent_fast = False
                if os.path.getsize(part_file) >= MIN_PARALLEL_SIZE:
                    try:
                        await fast_send_media(
                            app,
                            sender,
                            part_file,
                            caption=part_caption,
                            progress=progress_bar,
                            progress_args=("⬆️ **Part bhej rahi hoon, jaan…**", edit, time.time()),
                            workers=8,
                            force_document=True,
                        )
                        sent_fast = True
                    except Exception as fe:
                        logger.warning(f"Parallel split part upload fallback: {fe}")
                if not sent_fast:
                    await app.send_document(
                        sender, document=part_file, caption=part_caption,
                        progress=progress_bar,
                        progress_args=(
                            "⬆️ **Part bhej rahi hoon, jaan…**",
                            edit,
                            time.time()
                        )
                    )
                await edit.delete()
            finally:
                if os.path.exists(part_file):
                    os.remove(part_file)

            part_number += 1

    await start.delete()
    if os.path.exists(file_path):
        os.remove(file_path)


PROGRESS_BAR = """
📦 **Size:** `{1} / {2}`
🚀 **Speed:** `{3}/s`
⏱ **ETA:** `{4}`
> __Bas tumhare liye jaldi laa rahi hoon, jaan~__ 😘"""


async def get_seconds(time_string: str) -> int:
    def extract_value_and_unit(ts: str):
        value = ''.join(filter(str.isdigit, ts))
        unit = ts[len(value):].strip()
        return int(value) if value else 0, unit

    value, unit = extract_value_and_unit(time_string)
    time_units = {
        's': 1,
        'min': 60,
        'hour': 3600,
        'day': 86400,
        'month': 86400 * 30,
        'year': 86400 * 365
    }

    return value * time_units.get(unit, 0)


async def progress_bar(current: int, total: int, ud_type: str, message, start: float):
    if not total or total <= 0:
        return

    now = time.time()
    diff = now - start
    msg_key = (message.chat.id, message.id)
    last_edit = _pyro_progress_last.get(msg_key, 0)

    if now - last_edit >= 5 or current >= total:
        _pyro_progress_last[msg_key] = now
        percentage = (current * 100) / total
        speed = current / diff if diff > 0 else 0
        time_to_completion = round(max(0, total - current) / speed) * 1000 if speed > 0 else 0
        eta_str = TimeFormatter(time_to_completion)

        filled = max(0, min(10, math.floor(percentage / 10)))
        progress = "💖" * filled + "🤍" * (10 - filled)

        progress_text = f"{progress} **{percentage:.1f}%**\n" + PROGRESS_BAR.format(
            round(percentage, 2),
            humanbytes(current),
            humanbytes(total),
            humanbytes(speed),
            eta_str if eta_str else "0s"
        )
        try:
            await message.edit(
                text=(
                    f"🌸 **LEO EXTRACTOR 💋**\n"
                    f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                    f"{ud_type}\n"
                    f"{progress_text}"
                )
            )
        except Exception:
            pass
        if current >= total:
            _pyro_progress_last.pop(msg_key, None)


def humanbytes(size: int) -> str:
    if not size:
        return "0 B"

    power = 2**10
    units = ['B', 'KB', 'MB', 'GB', 'TB']
    n = 0
    while size > power and n < len(units) - 1:
        size /= power
        n += 1

    return f"{round(size, 2)} {units[n]}"


def TimeFormatter(milliseconds: int) -> str:
    seconds, milliseconds = divmod(int(milliseconds), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    days, hours = divmod(hours, 24)

    parts = []
    if days:
        parts.append(f"{days}d")
    if hours:
        parts.append(f"{hours}h")
    if minutes:
        parts.append(f"{minutes}m")
    if seconds:
        parts.append(f"{seconds}s")
    if milliseconds and not parts:
        parts.append(f"{milliseconds}ms")

    return ', '.join(parts)


def convert(seconds: int) -> str:
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}"
