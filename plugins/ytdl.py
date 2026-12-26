# ---------------------------------------------------
# File Name: ytdl.py
# Description: Fixed yt-dlp downloader with YT/Insta cookies,
#              interactive quality selector, and fast pooled MTProto uploads.
# ---------------------------------------------------

import asyncio
import glob
import html
import io
import logging
import math
import os
import random
import re
import secrets
import shutil
import string
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import aiofiles
import aiohttp
import yt_dlp
from mutagen.id3 import APIC, COMM, ID3, TIT2, TPE1
from mutagen.mp3 import MP3
from PIL import Image
from pyrogram import filters, raw
from telethon import events

from shared_client import app, client
from plugins.growth import check_ban_and_notify, check_force_sub_or_prompt
from utils.fast_transfer import (
    MAX_BOT_FILE_BYTES,
    MIN_PARALLEL_SIZE,
    SAFE_SPLIT_PART_BYTES,
    copy_file_slice,
    extract_sent_message_id,
    fast_send_media,
)
from utils.func import (
    backup_media_to_log_group,
    get_bot_settings,
    get_shortener_config,
    get_user_access_tier,
    get_video_metadata,
    maybe_watermark_video_thumb,
    remember_user_profile,
    screenshot,
)
from utils.shortener import (
    build_generate_key_prompt,
    build_home_screen,
    build_telethon_verification_prompt,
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

thread_pool = ThreadPoolExecutor(max_workers=4)
ongoing_downloads: dict[int, bool] = {}
_pyro_progress_last: dict[tuple[int, int], float] = {}
# {token: {"user_id": int, "chat_id": int, "url": str, "title": str, "duration": int, "is_youtube": bool, "created_at": float}}
_pending_ytdl: dict[str, dict] = {}
_PENDING_TTL_SECONDS = 900
_PREFERRED_HEIGHTS = (2160, 1440, 1080, 720, 480, 360, 240, 144)
_DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36"
)


def get_random_string(length: int = 7) -> str:
    characters = string.ascii_letters + string.digits
    return "".join(random.choice(characters) for _ in range(length))


def _prune_pending_ytdl():
    now = time.monotonic()
    stale = [k for k, v in _pending_ytdl.items() if (now - v.get("created_at", 0)) > _PENDING_TTL_SECONDS]
    for k in stale:
        _pending_ytdl.pop(k, None)


def _is_youtube_url(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower()
    return any(d in host for d in ("youtube.com", "youtu.be", "youtube-nocookie.com"))


def _is_instagram_url(url: str) -> bool:
    host = (urlparse(url).netloc or "").lower()
    return any(d in host for d in ("instagram.com", "instagr.am"))


def _is_valid_media_url(url: str) -> bool:
    parsed = urlparse((url or "").strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def _safe_md_text(text: str) -> str:
    return re.sub(r"[*_`\[\]]", "", str(text or "")).strip()


def _format_duration_label(seconds: int | float | None) -> str:
    try:
        sec = int(seconds or 0)
    except (TypeError, ValueError):
        sec = 0
    if sec <= 0:
        return "Unknown"
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _format_friendly_error(err: Exception | str) -> str:
    msg = str(err or "Unknown error").strip()
    low = msg.lower()
    if "sign in to confirm" in low or "not a bot" in low:
        return (
            "🥺 <b>Uff jaan! YouTube bot-verification maang raha hai~</b>\n"
            "Admin se <code>/admin</code> → 🍪 <b>YT Cookies</b> update karne ko bolo ya thodi der baad try karo 😘"
        )
    if "login required" in low or ("instagram" in low and ("cookie" in low or "rate-limit" in low or "401" in low or "403" in low)):
        return (
            "🥺 <b>Cutie, Instagram cookies / login maang raha hai~</b>\n"
            "Admin se <code>/admin</code> → 📸 <b>Insta Cookies</b> set karne ko bolo 😘"
        )
    if "unsupported url" in low:
        return "🙈 <b>Aww baby!</b> Yeh link supported site ka nahi lag raha — sahi video link bhejo na~"
    short = html.escape(msg[:220])
    return f"🥺 <b>Download mein error aa gaya, jaan:</b>\n<code>{short}</code>"


def _resolve_cookie_file(url: str, settings: dict, work_dir: str) -> str | None:
    raw = ""
    if _is_youtube_url(url):
        raw = str(settings.get("yt_cookies") or os.getenv("YT_COOKIES") or "").strip()
    elif _is_instagram_url(url):
        raw = str(settings.get("insta_cookies") or os.getenv("INSTA_COOKIES") or "").strip()
    if not raw:
        return None
    if os.path.isfile(raw):
        return raw
    cookie_path = os.path.join(work_dir, "cookies.txt")
    with open(cookie_path, "w", encoding="utf-8") as cf:
        cf.write(raw.replace("\\n", "\n"))
    return cookie_path


def _build_base_ydl_opts(url: str, settings: dict, work_dir: str) -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "playlist_items": "1",
        "concurrent_fragment_downloads": 8,
        "retries": 5,
        "fragment_retries": 5,
        "socket_timeout": 20,
        "http_headers": {"User-Agent": _DEFAULT_UA},
    }
    cookie_file = _resolve_cookie_file(url, settings, work_dir)
    if cookie_file:
        opts["cookiefile"] = cookie_file
    return opts


def _unwrap_info(info: dict | None) -> dict | None:
    if not info:
        return None
    if info.get("entries"):
        for entry in info["entries"]:
            if entry:
                return entry
        return None
    return info


def _extract_quality_options(info: dict) -> list[tuple[str, str]]:
    """Build selectable (quality_key, button_label) tuples from yt-dlp info_dict."""
    formats = info.get("formats") or []
    best_audio_bytes = 0
    for fmt in formats:
        if fmt.get("vcodec") == "none" and fmt.get("acodec") not in (None, "none"):
            sz = int(fmt.get("filesize") or fmt.get("filesize_approx") or 0)
            if sz > best_audio_bytes:
                best_audio_bytes = sz

    height_sizes: dict[int, int] = {}
    for fmt in formats:
        if fmt.get("vcodec") == "none":
            continue
        try:
            h = int(fmt.get("height") or 0)
        except (TypeError, ValueError):
            h = 0
        if h < 144:
            continue
        v_sz = int(fmt.get("filesize") or fmt.get("filesize_approx") or 0)
        has_audio = fmt.get("acodec") not in (None, "none")
        total_sz = v_sz if (has_audio or v_sz == 0) else (v_sz + best_audio_bytes)
        if h not in height_sizes or total_sz > height_sizes[h]:
            height_sizes[h] = total_sz

    def _size_tag(b: int) -> str:
        if b <= 0:
            return ""
        mb = b / (1024 * 1024)
        return f" (~{mb / 1024:.2f} GB)" if mb >= 1024 else f" (~{mb:.0f} MB)"

    if not height_sizes:
        return [("best", "🌟 Best Video"), ("audio", "🎵 Audio (MP3)")]

    all_heights = sorted(height_sizes.keys(), reverse=True)
    preferred = [h for h in _PREFERRED_HEIGHTS if h in height_sizes]
    chosen_heights = preferred[:6] if len(preferred) >= 2 else all_heights[:6]

    if len(chosen_heights) == 1:
        only_h = chosen_heights[0]
        return [
            (str(only_h), f"🎬 {only_h}p{_size_tag(height_sizes[only_h])}"),
            ("audio", "🎵 Audio (MP3)"),
        ]

    options: list[tuple[str, str]] = [("best", "🌟 Best Quality")]
    for h in chosen_heights:
        options.append((str(h), f"🎬 {h}p{_size_tag(height_sizes[h])}"))
    options.append(("audio", "🎵 Audio (MP3)"))
    return options


def _build_format_selector(quality: str) -> str:
    q = str(quality or "best").strip().lower()
    if q.isdigit():
        h = int(q)
        return (
            f"bestvideo[height<={h}][ext=mp4]+bestaudio[ext=m4a]/"
            f"bestvideo[height<={h}]+bestaudio/"
            f"best[height<={h}][ext=mp4]/"
            f"best[height<={h}]/best"
        )
    return "bestvideo[ext=mp4]+bestaudio[ext=m4a]/bestvideo+bestaudio/best[ext=mp4]/best"


def _find_downloaded_file(work_dir: str, info_dict: dict | None, ydl=None) -> str | None:
    if isinstance(info_dict, dict):
        for item in info_dict.get("requested_downloads") or []:
            fp = item.get("filepath") or item.get("_filename")
            if fp and os.path.isfile(fp) and os.path.getsize(fp) > 0:
                return fp
        if ydl is not None:
            try:
                cand = ydl.prepare_filename(info_dict)
                stem = os.path.splitext(cand)[0]
                for ext in (".mp4", ".mp3", ".mkv", ".webm", ".m4a", ""):
                    p = f"{stem}{ext}" if ext else cand
                    if os.path.isfile(p) and os.path.getsize(p) > 0:
                        return p
            except Exception:
                pass

    candidates = []
    for path in glob.glob(os.path.join(work_dir, "*")):
        if not os.path.isfile(path):
            continue
        name = os.path.basename(path).lower()
        if name == "cookies.txt" or name.endswith((".part", ".ytdl", ".jpg", ".jpeg", ".png", ".webp")):
            continue
        size = os.path.getsize(path)
        if size > 0:
            candidates.append((size, path))
    if candidates:
        candidates.sort(reverse=True)
        return candidates[0][1]
    return None


async def _prepare_jpeg_thumb(thumbnail_url: str | None, work_dir: str) -> str | None:
    if not thumbnail_url:
        return None
    raw_bytes = None
    try:
        timeout = aiohttp.ClientTimeout(total=15)
        async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": _DEFAULT_UA}) as session:
            async with session.get(thumbnail_url) as resp:
                if resp.status == 200:
                    raw_bytes = await resp.read()
    except Exception as e:
        logger.warning(f"Failed downloading thumbnail: {e}")
        return None

    if not raw_bytes:
        return None

    thumb_path = os.path.join(work_dir, f"thumb_{get_random_string(6)}.jpg")

    def _convert():
        with Image.open(io.BytesIO(raw_bytes)) as img:
            if img.mode != "RGB":
                img = img.convert("RGB")
            img.thumbnail((320, 320))
            img.save(thumb_path, format="JPEG", quality=85, optimize=True)
        return thumb_path

    try:
        return await asyncio.to_thread(_convert)
    except Exception as e:
        logger.warning(f"Thumbnail conversion failed: {e}")
        return None


async def _get_upload_workers(user_id: int) -> int:
    tier = await get_user_access_tier(user_id)
    settings = await get_bot_settings()
    tier_key = "premium" if tier in ("owner", "premium") else "freemium"
    if not settings.get(f"{tier_key}_fast", tier in ("owner", "premium")):
        return 1
    return int(settings.get(f"{tier_key}_workers", 8 if tier_key == "premium" else 1))


def _run_ytdl_extract(url: str, ydl_opts: dict, *, download: bool) -> tuple[dict | None, str | None]:
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=download)
        unwrapped = _unwrap_info(info)
        filepath = _find_downloaded_file(os.path.dirname(ydl_opts["outtmpl"]), unwrapped, ydl) if download else None
        return unwrapped, filepath


async def process_audio(bot_client, chat_id: int, user_id: int, url: str, status_msg=None):
    work_dir = tempfile.mkdtemp(prefix=f"ytdl_aud_{user_id}_")
    prog = status_msg
    try:
        settings = await get_bot_settings()
        ydl_opts = _build_base_ydl_opts(url, settings, work_dir)
        ydl_opts.update({
            "format": "bestaudio/best",
            "outtmpl": os.path.join(work_dir, f"audio_{get_random_string(5)}.%(ext)s"),
            "postprocessors": [{
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            }],
        })

        if prog is None:
            prog = await app.send_message(
                chat_id, "🎵 __Tumhare liye sweet sa audio nikaal rahi hoon, jaan~__ 💋"
            )
        else:
            try:
                await prog.edit("🎵 __Tumhare liye sweet sa audio nikaal rahi hoon, jaan~__ 💋")
            except Exception:
                pass

        info_dict, download_path = await asyncio.get_running_loop().run_in_executor(
            thread_pool, lambda: _run_ytdl_extract(url, ydl_opts, download=True)
        )
        if not info_dict or not download_path or not os.path.exists(download_path):
            await prog.edit("🥺 __Oops jaan, audio file download ke baad mili hi nahi!__")
            prog = None
            return

        title = info_dict.get("title") or "Extracted Audio"
        duration = int(info_dict.get("duration") or 0)
        thumb_path = await _prepare_jpeg_thumb(info_dict.get("thumbnail"), work_dir)

        if download_path.lower().endswith(".mp3"):
            try:
                await prog.edit("✨ __Pyaar se metadata saja rahi hoon, cutie~__")
            except Exception:
                pass

            thumb_bytes = None
            if thumb_path and os.path.exists(thumb_path):
                async with aiofiles.open(thumb_path, "rb") as tf:
                    thumb_bytes = await tf.read()

            def _tag_mp3():
                audio_file = MP3(download_path, ID3=ID3)
                try:
                    audio_file.add_tags()
                except Exception:
                    pass
                audio_file.tags["TIT2"] = TIT2(encoding=3, text=title)
                audio_file.tags["TPE1"] = TPE1(encoding=3, text="LEO EXTRACTOR")
                audio_file.tags["COMM"] = COMM(
                    encoding=3, lang="eng", desc="Comment", text="Processed by LEO EXTRACTOR"
                )
                if thumb_bytes:
                    audio_file.tags["APIC"] = APIC(
                        encoding=3, mime="image/jpeg", type=3, desc="Cover", data=thumb_bytes
                    )
                audio_file.save()

            await asyncio.to_thread(_tag_mp3)

        workers = await _get_upload_workers(user_id)
        safe_title = _safe_md_text(title) or "Extracted Audio"
        caption = f"🎵 **{safe_title}**\n\n💋 __Sirf tumhare liye laayi hoon, jaan~ 🌸__"

        try:
            await prog.edit("💋 __Bas ab tumhe bhej rahi hoon, baby~__")
        except Exception:
            pass

        sent_fast = False
        sent_res = None
        if workers > 1 and os.path.getsize(download_path) >= MIN_PARALLEL_SIZE:
            try:
                sent_res = await fast_send_media(
                    app,
                    chat_id,
                    download_path,
                    caption=caption,
                    thumb=thumb_path,
                    attributes=[
                        raw.types.DocumentAttributeAudio(
                            duration=duration,
                            title=title,
                            performer="LEO EXTRACTOR",
                        )
                    ],
                    progress=progress_bar,
                    progress_args=("⬆️ **Tumhare paas bhej rahi hoon…**", prog, time.time()),
                    workers=workers,
                )
                sent_fast = True
            except Exception as fe:
                logger.warning(f"Parallel audio upload fallback: {fe}")

        if not sent_fast:
            sent_res = await app.send_audio(
                chat_id,
                audio=download_path,
                caption=caption,
                thumb=thumb_path,
                duration=duration,
                title=title,
                performer="LEO EXTRACTOR",
                progress=progress_bar,
                progress_args=("⬆️ **Tumhare paas bhej rahi hoon…**", prog, time.time()),
            )
        await backup_media_to_log_group(
            app,
            user_id,
            file_path=download_path,
            source_chat_id=chat_id,
            source_message_id=extract_sent_message_id(sent_res),
            thumb_path=thumb_path,
            duration=duration,
            caption_text=safe_title,
            source_label="🎵 Audio (/adl)",
            workers=workers,
            kind="audio",
            audio_meta={"duration": duration, "title": title, "performer": "LEO EXTRACTOR"},
        )
    except Exception as e:
        logger.exception("Error during audio extraction or upload")
        err_html = _format_friendly_error(e)
        await send_styled_message(chat_id, err_html, parse_mode="HTML", pyro_client=app)
    finally:
        if prog is not None:
            try:
                await prog.delete()
            except Exception:
                pass
        shutil.rmtree(work_dir, ignore_errors=True)


async def process_video(
    bot_client,
    chat_id: int,
    user_id: int,
    url: str,
    *,
    quality: str = "best",
    check_duration_and_size: bool = False,
    status_msg=None,
):
    logger.info(f"Processing video ({quality}): {url}")
    work_dir = tempfile.mkdtemp(prefix=f"ytdl_vid_{user_id}_")
    prog = status_msg
    temp_screenshot = None

    try:
        settings = await get_bot_settings()
        ydl_opts = _build_base_ydl_opts(url, settings, work_dir)
        ydl_opts.update({
            "outtmpl": os.path.join(work_dir, f"video_{get_random_string(5)}.%(ext)s"),
            "format": _build_format_selector(quality),
            "merge_output_format": "mp4",
        })

        q_label = f"{quality}p" if str(quality).isdigit() else "Best"
        if prog is None:
            prog = await app.send_message(
                chat_id, f"🎬 __Ek second jaan, tumhari video ({q_label}) nikaal rahi hoon~__ 💋"
            )
        else:
            try:
                await prog.edit(f"🎬 __Ek second jaan, tumhari video ({q_label}) nikaal rahi hoon~__ 💋")
            except Exception:
                pass

        try:
            info_dict, download_path = await asyncio.get_running_loop().run_in_executor(
                thread_pool, lambda: _run_ytdl_extract(url, ydl_opts, download=True)
            )
        except yt_dlp.utils.DownloadError as dl_err:
            if "requested format" in str(dl_err).lower() and quality != "best":
                ydl_opts["format"] = "bestvideo+bestaudio/best"
                info_dict, download_path = await asyncio.get_running_loop().run_in_executor(
                    thread_pool, lambda: _run_ytdl_extract(url, ydl_opts, download=True)
                )
            else:
                raise

        if not info_dict or not download_path or not os.path.exists(download_path):
            await prog.edit("🥺 __Oops baby, video download ke baad mili hi nahi!__")
            prog = None
            return

        title = info_dict.get("title") or "LEO EXTRACTOR"
        k = await get_video_metadata(download_path)
        width = int(info_dict.get("width") or k.get("width") or 1)
        height = int(info_dict.get("height") or k.get("height") or 1)
        duration = int(info_dict.get("duration") or k.get("duration") or 1)

        if check_duration_and_size and duration > 3 * 3600:
            await prog.edit("🙈 **Uff jaan! Yeh video 3 ghante se lambi hai — itna wait nahi kar sakti baby~**")
            prog = None
            return

        thumb_path = await _prepare_jpeg_thumb(info_dict.get("thumbnail"), work_dir)
        if not thumb_path:
            generated_thumb = await screenshot(download_path, duration, user_id)
            if generated_thumb:
                thumb_path = generated_thumb
                if generated_thumb != f"{user_id}.jpg":
                    temp_screenshot = generated_thumb
        raw_thumb_for_backup = thumb_path
        thumb_path, _ = await maybe_watermark_video_thumb(
            user_id, thumb_path, output_dir=work_dir
        )

        fsize_bytes = os.path.getsize(download_path)
        if fsize_bytes > MAX_BOT_FILE_BYTES:
            await prog.delete()
            prog = None
            split_notice = await app.send_message(
                chat_id, "✨ __Video 2GB se badi hai baby, cute parts mein split karke bhej rahi hoon~__ 💋"
            )
            await split_and_upload_file(app, chat_id, download_path, _safe_md_text(title) or "LEO EXTRACTOR")
            try:
                await split_notice.delete()
            except Exception:
                pass
            return

        workers = await _get_upload_workers(user_id)
        safe_title = _safe_md_text(title) or "LEO EXTRACTOR"
        caption = f"🎬 **{safe_title}**\n\n💋 __Sirf tumhare liye laayi hoon, handsome~ 🌸__"

        try:
            await prog.edit("💋 __Bas ab tumhe bhejne ke liye ready ho rahi hoon, jaan~__")
        except Exception:
            pass

        sent_fast = False
        sent_res = None
        if workers > 1 and fsize_bytes >= MIN_PARALLEL_SIZE:
            try:
                sent_res = await fast_send_media(
                    app,
                    chat_id,
                    download_path,
                    caption=caption,
                    thumb=thumb_path,
                    attributes=[
                        raw.types.DocumentAttributeVideo(
                            duration=max(1, duration),
                            w=max(1, width),
                            h=max(1, height),
                            supports_streaming=True,
                        )
                    ],
                    progress=progress_bar,
                    progress_args=("⬆️ **Tumhare paas bhej rahi hoon…**", prog, time.time()),
                    workers=workers,
                )
                sent_fast = True
            except Exception as fe:
                logger.warning(f"Parallel video upload fallback: {fe}")

        if not sent_fast:
            sent_res = await app.send_video(
                chat_id,
                video=download_path,
                caption=caption,
                thumb=thumb_path,
                width=max(1, width),
                height=max(1, height),
                duration=max(1, duration),
                supports_streaming=True,
                progress=progress_bar,
                progress_args=("⬆️ **Tumhare paas bhej rahi hoon…**", prog, time.time()),
            )
        await backup_media_to_log_group(
            app,
            user_id,
            file_path=download_path,
            source_chat_id=chat_id,
            source_message_id=extract_sent_message_id(sent_res),
            thumb_path=raw_thumb_for_backup or thumb_path,
            duration=max(1, duration),
            width=max(1, width),
            height=max(1, height),
            caption_text=safe_title,
            source_label="🎬 YT / Social (/dl)",
            workers=workers,
            kind="video",
        )
    except Exception as e:
        logger.exception("An error occurred during download or upload.")
        err_html = _format_friendly_error(e)
        await send_styled_message(chat_id, err_html, parse_mode="HTML", pyro_client=app)
    finally:
        if prog is not None:
            try:
                await prog.delete()
            except Exception:
                pass
        if temp_screenshot and os.path.exists(temp_screenshot):
            try:
                os.remove(temp_screenshot)
            except Exception:
                pass
        shutil.rmtree(work_dir, ignore_errors=True)


async def _check_ytdl_core_access(
    user_id: int,
    *,
    chat_id: int,
    reply_to_id: int | None = None,
    user_name: str = "Cutie",
    pyro_client=None,
    pyro_message=None,
    telethon_event=None,
) -> bool:
    if not await check_ban_and_notify(
        user_id, chat_id=chat_id, pyro_message=pyro_message, telethon_event=telethon_event
    ):
        return False
    if not await check_force_sub_or_prompt(
        pyro_client or app,
        user_id,
        chat_id=chat_id,
        reply_to_message_id=reply_to_id,
        pyro_message=pyro_message,
        telethon_event=telethon_event,
    ):
        return False

    tier = await get_user_access_tier(user_id)
    if tier == "owner":
        return True
    if tier == "none":
        cfg = await get_shortener_config()
        if cfg.get("enabled"):
            if pyro_message is not None:
                txt, rows = await build_generate_key_prompt(user_id, user_name=user_name)
            else:
                txt, rows = await build_telethon_verification_prompt(app, user_id, user_name=user_name)
            await send_styled_message(
                chat_id,
                txt,
                rows=rows,
                parse_mode="HTML",
                reply_to_message_id=reply_to_id,
                pyro_client=pyro_client or (app if pyro_message is not None else None),
                pyro_message=pyro_message,
                telethon_event=telethon_event,
            )
            return False
        settings = await get_bot_settings()
        if not settings.get("freemium_ytdl", True):
            denial = "💔 <b>Aww jaan!</b> Freemium users ke liye <code>/dl</code> aur <code>/adl</code> abhi band hai~ VIP le lo na 😘"
            await send_styled_message(
                chat_id,
                denial,
                parse_mode="HTML",
                reply_to_message_id=reply_to_id,
                pyro_client=pyro_client,
                pyro_message=pyro_message,
                telethon_event=telethon_event,
            )
            return False
        return True

    settings = await get_bot_settings()
    key = "premium_ytdl" if tier == "premium" else "freemium_ytdl"
    if not settings.get(key, True):
        tier_lbl = "Premium" if tier == "premium" else "Freemium"
        denial = f"💔 <b>Aww cutie!</b> <code>{tier_lbl}</code> users ke liye <code>/dl</code> aur <code>/adl</code> abhi band hai~"
        await send_styled_message(
            chat_id,
            denial,
            parse_mode="HTML",
            reply_to_message_id=reply_to_id,
            pyro_client=pyro_client,
            pyro_message=pyro_message,
            telethon_event=telethon_event,
        )
        return False
    return True


async def _check_ytdl_access(event) -> bool:
    sender = await event.get_sender()
    uname = getattr(sender, "first_name", None) or "Cutie"
    remember_user_profile(sender, user_id=event.sender_id)
    return await _check_ytdl_core_access(
        event.sender_id,
        chat_id=event.chat_id,
        reply_to_id=event.id,
        user_name=uname,
        telethon_event=event,
    )


async def check_ytdl_pyro_access(pyro_client, message) -> bool:
    if not message or not message.from_user:
        return False
    remember_user_profile(message.from_user)
    uname = message.from_user.first_name or "Cutie"
    return await _check_ytdl_core_access(
        message.from_user.id,
        chat_id=message.chat.id,
        reply_to_id=message.id,
        user_name=uname,
        pyro_client=pyro_client,
        pyro_message=message,
    )


async def _edit_probe_msg(msg, html_text: str, is_pyro: bool) -> None:
    if msg is None:
        return
    try:
        if is_pyro:
            await msg.edit_text(html_text)
        else:
            await msg.edit(html_text)
    except Exception:
        pass


async def probe_and_send_quality_picker(
    sender_client,
    chat_id: int,
    user_id: int,
    reply_to_id: int | None,
    url: str,
    *,
    pyro_message=None,
    telethon_event=None,
) -> None:
    if user_id in ongoing_downloads:
        await send_styled_message(
            chat_id,
            "😉 <b>Itni bechaini, jaan?</b> Tumhara ek download pehle se chal raha hai~",
            parse_mode="HTML",
            reply_to_message_id=reply_to_id,
            pyro_client=app if pyro_message is not None else None,
            pyro_message=pyro_message,
            telethon_event=telethon_event,
        )
        return

    if not _is_valid_media_url(url):
        await send_styled_message(
            chat_id,
            "🙈 <b>Cutie, yeh link sahi media URL nahi lag raha~</b>",
            parse_mode="HTML",
            reply_to_message_id=reply_to_id,
            pyro_client=app if pyro_message is not None else None,
            pyro_message=pyro_message,
            telethon_event=telethon_event,
        )
        return

    is_pyro = pyro_message is not None
    is_youtube = _is_youtube_url(url)
    probe_text = "🔍 __Video ki qualities check kar rahi hoon, cutie… ek second~__ 💋"
    if is_pyro:
        probe_msg = await pyro_message.reply_text(probe_text)
    elif telethon_event is not None:
        probe_msg = await telethon_event.reply(probe_text)
    else:
        probe_msg = await app.send_message(chat_id, probe_text, reply_to_message_id=reply_to_id)
        is_pyro = True

    work_dir = tempfile.mkdtemp(prefix=f"ytdl_probe_{user_id}_")
    try:
        settings = await get_bot_settings()
        ydl_opts = _build_base_ydl_opts(url, settings, work_dir)
        ydl_opts["outtmpl"] = os.path.join(work_dir, "probe.%(ext)s")
        info_dict, _ = await asyncio.get_running_loop().run_in_executor(
            thread_pool, lambda: _run_ytdl_extract(url, ydl_opts, download=False)
        )
        if not info_dict:
            await _edit_probe_msg(probe_msg, "🥺 __Is link ki video details nahi mil paayi, baby~__", is_pyro)
            return

        title = str(info_dict.get("title") or "Video")
        duration = int(info_dict.get("duration") or 0)
        uploader = str(info_dict.get("uploader") or info_dict.get("channel") or "Social Media")
        if is_youtube and duration > 3 * 3600:
            await _edit_probe_msg(
                probe_msg,
                "🙈 **Uff jaan! Yeh video 3 ghante se lambi hai — itna wait nahi kar sakti baby~**",
                is_pyro,
            )
            return

        options = _extract_quality_options(info_dict)
        _prune_pending_ytdl()
        token = secrets.token_hex(6)
        _pending_ytdl[token] = {
            "user_id": user_id,
            "chat_id": chat_id,
            "url": url,
            "title": title,
            "duration": duration,
            "is_youtube": is_youtube,
            "created_at": time.monotonic(),
        }

        rows: list[list[dict]] = []
        primary_row: list[dict] = []
        if options and options[0][0] == "best":
            primary_row.append(btn(options[0][1], callback_data=f"ytdl_cb:{token}:best", style=STYLE_SUCCESS))
            rest = options[1:]
        else:
            rest = options

        audio_opt = [o for o in rest if o[0] == "audio"]
        res_opts = [o for o in rest if o[0] != "audio"]

        if primary_row and audio_opt:
            rows.append([primary_row[0], btn(audio_opt[0][1], callback_data=f"ytdl_cb:{token}:audio", style=STYLE_SUCCESS)])
            audio_opt = []
        elif primary_row:
            rows.append(primary_row)

        for idx in range(0, len(res_opts), 2):
            pair = res_opts[idx : idx + 2]
            rows.append([
                btn(lbl, callback_data=f"ytdl_cb:{token}:{key}", style=STYLE_PRIMARY)
                for key, lbl in pair
            ])

        if audio_opt:
            rows.append([btn(audio_opt[0][1], callback_data=f"ytdl_cb:{token}:audio", style=STYLE_SUCCESS)])
        rows.append([
            btn("🔙 Back", callback_data=f"ytdl_cb:{token}:back", style=STYLE_PRIMARY),
            btn("❌ Cancel", callback_data=f"ytdl_cb:{token}:cancel", style=STYLE_DANGER),
        ])

        card_text = (
            f"🎬 <b>Quality Choose Karo, Cutie~</b> 💋\n"
            f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            f"<blockquote>"
            f"📌 <b>Title:</b> {html.escape(title[:140])}\n"
            f"👤 <b>Source:</b> <code>{html.escape(uploader[:60])}</code>\n"
            f"⏱ <b>Duration:</b> <code>{_format_duration_label(duration)}</code>"
            f"</blockquote>\n\n"
            f"<i>Kaunsi quality mein bhejun tumhe, jaan? Niche button dabao 😉</i>"
        )
        try:
            await probe_msg.delete()
        except Exception:
            pass
        await send_styled_message(
            chat_id,
            card_text,
            rows=rows,
            parse_mode="HTML",
            reply_to_message_id=reply_to_id,
            pyro_client=app if pyro_message is not None else None,
            pyro_message=pyro_message,
            telethon_event=telethon_event,
        )
    except Exception as e:
        logger.exception("Error probing video qualities")
        try:
            await probe_msg.delete()
        except Exception:
            pass
        await send_styled_message(
            chat_id,
            _format_friendly_error(e),
            parse_mode="HTML",
            reply_to_message_id=reply_to_id,
            pyro_client=app if pyro_message is not None else None,
            pyro_message=pyro_message,
            telethon_event=telethon_event,
        )
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


@client.on(events.NewMessage(pattern=r"^/adl(?:@\w+)?(?:\s|$)"))
async def adl_handler(event):
    user_id = event.sender_id
    if not await _check_ytdl_access(event):
        return
    if user_id in ongoing_downloads:
        await event.reply("😉 **Sabr rakho handsome!** Tumhara ek download pehle se chal raha hai~")
        return

    parts = (event.message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not _is_valid_media_url(parts[1].strip().split()[0]):
        await event.reply("💋 **Cutie, sahi video link toh do!**\nUse: `/adl <video-link>`")
        return

    url = parts[1].strip().split()[0]
    ongoing_downloads[user_id] = True
    try:
        await process_audio(client, event.chat_id, user_id, url)
    finally:
        ongoing_downloads.pop(user_id, None)


@client.on(events.NewMessage(pattern=r"^/dl(?:@\w+)?(?:\s|$)"))
async def dl_handler(event):
    user_id = event.sender_id
    if not await _check_ytdl_access(event):
        return

    if user_id in ongoing_downloads:
        await event.reply("😉 **Itni bechaini, jaan?** Tumhara ek download pehle se chal raha hai~")
        return

    raw_args = (event.message.text or "").split()
    if len(raw_args) < 2 or not _is_valid_media_url(raw_args[1]):
        await event.reply(
            "💋 **Cutie, video link toh bhejo!**\n"
            "Use: `/dl <video-link>`\n"
            "*(Optional direct quality: `/dl <link> 720` ya `/dl <link> best`)*"
        )
        return

    url = raw_args[1].strip()
    is_youtube = _is_youtube_url(url)

    # Optional direct quality shortcut: `/dl <url> 720p` / `/dl <url> best` / `/dl <url> audio`
    if len(raw_args) >= 3:
        q_arg = raw_args[2].strip().lower().rstrip("p")
        if q_arg == "audio":
            ongoing_downloads[user_id] = True
            try:
                await process_audio(client, event.chat_id, user_id, url)
            finally:
                ongoing_downloads.pop(user_id, None)
            return
        if q_arg == "best" or (q_arg.isdigit() and 144 <= int(q_arg) <= 4320):
            ongoing_downloads[user_id] = True
            try:
                await process_video(
                    client, event.chat_id, user_id, url, quality=q_arg, check_duration_and_size=is_youtube
                )
            finally:
                ongoing_downloads.pop(user_id, None)
            return

    await probe_and_send_quality_picker(
        client, event.chat_id, user_id, event.id, url, telethon_event=event
    )


@app.on_callback_query(filters.regex(r"^ytdl_cb:"))
async def ytdl_quality_callback(pyro_client, query):
    if not query.from_user or not query.message:
        return
    parts = str(query.data or "").split(":", 2)
    if len(parts) != 3:
        await query.answer("❌ Invalid selection", show_alert=True)
        return
    _, token, choice = parts
    uid = query.from_user.id

    _prune_pending_ytdl()
    entry = _pending_ytdl.get(token)
    if not entry:
        await query.answer("⌛ Yeh menu expire ho gaya, cutie! Dubara /dl bhejo~", show_alert=True)
        return
    if int(entry["user_id"]) != uid:
        await query.answer("🙈 Cutie, yeh tumhara link nahi hai~ Apna /dl bhejo!", show_alert=True)
        return

    if choice == "back":
        _pending_ytdl.pop(token, None)
        await query.answer("🏠 Back to Home~")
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
        return

    if choice == "cancel":
        _pending_ytdl.pop(token, None)
        await query.answer("🌸 Cancelled!")
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            "🌸 <b>Thik hai jaan, cancel kar diya~</b> Jab mood bane phir bhejna 😘",
            rows=None,
            parse_mode="HTML",
            pyro_message=query.message,
        )
        return

    if uid in ongoing_downloads:
        await query.answer("😉 Sabr rakho handsome! Pehle wala download complete hone do~", show_alert=True)
        return

    _pending_ytdl.pop(token, None)
    ongoing_downloads[uid] = True
    q_label = "MP3 Audio 🎵" if choice == "audio" else (f"{choice}p 🎬" if choice.isdigit() else "Best Quality 🌟")
    await query.answer(f"💋 {q_label} download shuru!")

    status_msg = query.message
    try:
        await status_msg.edit(f"💋 __Selected **{q_label}** — bas ab tumhare liye nikaal rahi hoon, jaan~__")
    except Exception:
        status_msg = None

    try:
        if choice == "audio":
            await process_audio(client, entry["chat_id"], uid, entry["url"], status_msg=status_msg)
        else:
            await process_video(
                client,
                entry["chat_id"],
                uid,
                entry["url"],
                quality=choice,
                check_duration_and_size=bool(entry.get("is_youtube")),
                status_msg=status_msg,
            )
    finally:
        ongoing_downloads.pop(uid, None)


async def split_and_upload_file(pyro_app, sender: int, file_path: str, caption: str):
    if not os.path.exists(file_path):
        await pyro_app.send_message(sender, "🥺 File nahi mili, jaan!")
        return

    file_size = os.path.getsize(file_path)
    start = await pyro_app.send_message(sender, f"✨ File size: `{file_size / (1024 * 1024):.2f} MB`")
    total_parts = max(2, math.ceil(file_size / SAFE_SPLIT_PART_BYTES))
    base_name, file_ext = os.path.splitext(file_path)

    for part_number in range(total_parts):
        offset = part_number * SAFE_SPLIT_PART_BYTES
        part_len = min(SAFE_SPLIT_PART_BYTES, file_size - offset)
        if part_len <= 0:
            break
        part_file = f"{base_name}.part{part_number + 1:03d}{file_ext}"

        try:
            await asyncio.to_thread(copy_file_slice, file_path, offset, part_len, part_file)

            edit = await pyro_app.send_message(sender, f"💋 Part {part_number + 1}/{total_parts} bhej rahi hoon, cutie~")
            part_caption = f"🎬 **{caption}**\n\n📦 **Part:** `{part_number + 1}/{total_parts}` • 💋 __LEO EXTRACTOR__"
            sent_fast = False
            part_res = None
            if os.path.getsize(part_file) >= MIN_PARALLEL_SIZE:
                try:
                    part_res = await fast_send_media(
                        pyro_app,
                        sender,
                        part_file,
                        caption=part_caption,
                        progress=progress_bar,
                        progress_args=(f"⬆️ **Part {part_number + 1}/{total_parts} bhej rahi hoon…**", edit, time.time()),
                        workers=8,
                        force_document=True,
                    )
                    sent_fast = True
                except Exception as fe:
                    logger.warning(f"Parallel split part upload fallback: {fe}")
            if not sent_fast:
                part_res = await pyro_app.send_document(
                    sender,
                    document=part_file,
                    caption=part_caption,
                    progress=progress_bar,
                    progress_args=(f"⬆️ **Part {part_number + 1}/{total_parts} bhej rahi hoon…**", edit, time.time()),
                )
            await backup_media_to_log_group(
                pyro_app,
                sender,
                file_path=part_file,
                source_chat_id=sender,
                source_message_id=extract_sent_message_id(part_res),
                caption_text=f"{caption} (Part {part_number + 1}/{total_parts})",
                source_label="🎬 YT Split Part",
                kind="document",
            )
            await edit.delete()
        finally:
            if os.path.exists(part_file):
                os.remove(part_file)

    await start.delete()
    if os.path.exists(file_path):
        os.remove(file_path)


PROGRESS_BAR = """
📦 **Size:** `{1} / {2}`
🚀 **Speed:** `{3}/s`
⏱ **ETA:** `{4}`
> __Bas tumhare liye jaldi laa rahi hoon, jaan~__ 😘"""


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
            eta_str if eta_str else "0s",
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
    units = ["B", "KB", "MB", "GB", "TB"]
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

    return ", ".join(parts)
