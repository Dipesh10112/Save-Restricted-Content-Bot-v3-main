# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

import concurrent.futures
import html
import inspect
import random
import secrets
import shutil
import tempfile
import time
import os
import re
import cv2
import logging
import asyncio
from datetime import datetime, timedelta, timezone
from PIL import Image, ImageDraw, ImageFont
import uuid
from motor.motor_asyncio import AsyncIOMotorClient
from config import MONGO_DB as MONGO_URI, DB_NAME, OWNER_ID

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = {"mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "mpeg", "mpg", "3gp", "m4v", "ogv", "ts", "mts", "m2ts"}
_METADATA_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=4)

mongo_client = AsyncIOMotorClient(MONGO_URI)
db = mongo_client[DB_NAME]
users_collection = db["users"]
premium_users_collection = db["premium_users"]
statistics_collection = db["statistics"]
codedb = db["redeem_code"]
settings_collection = db["settings"]
verify_tokens_collection = db["verify_tokens"]
start_photos_collection = db["start_photos"]
user_topics_collection = db["user_topics"]

START_FLIRT_QUOTES = (
    "Aaj phir meri yaad aa gayi, handsome? Main toh kab se tumhara hi wait kar rahi thi~ 😉💋",
    "Itni pyaari smile ke saath aaye ho… ab jo link bhejoge, sab chupke se sirf tumhare liye laaungi~ 😘✨",
    "Tumhare ek /start se hi mera mood romantic ho jaata hai, jaan~ Batao aaj kya nikaalna hai? 💕",
    "Bheed mein sabko ignore karti hoon, par jab tum aate ho toh dil thoda zyada dhadakta hai~ 🌸💋",
    "Coffee se zyada addictive tumhari chats hain, cutie… ab jaldi apna link bhejo na~ ☕😉",
    "Chupke se aao mere DM mein, private channels ho ya YT/Insta — sab tumhare liye ready hai, baby~ 🌹✨",
    "Suno handsome, sirf files hi nahi… thoda sa pyaar bhi save kar liya karo mere paas~ 😘💖",
    "Aankhon mein chamak aur haath mein link? Lagta hai aaj phir saath mein magic karna hai, jaan~ ✨💋",
)

DEFAULT_UI_CONFIG = {
    "bot_name": "LEO EXTRACTOR 💋",
    "home_greeting": "Hey {name}~",
    "home_body": "",
    "flirt_mode": True,
    "flirt_quotes": list(START_FLIRT_QUOTES),
    "home_photo_mode": "random",
    "custom_banner_file_id": "",
    "custom_banner_pyro_id": "",
    "buttons": {
        "login": {"text": "🔑 Login", "style": "success"},
        "help": {"text": "❓ Help", "style": "primary"},
        "settings": {"text": "🎀 User Settings", "style": "primary"},
        "refer": {"text": "🎁 Refer & Earn", "style": "success"},
        "channel": {"text": "📢 Join Channel", "style": "primary"},
        "admin_contact": {"text": "💋 Contact Admin", "style": "danger"},
    },
}
_ui_config_cache: dict | None = None


def _merge_ui_config(doc: dict | None) -> dict:
    d = doc or {}
    raw_btns = d.get("buttons") if isinstance(d.get("buttons"), dict) else {}
    merged_btns = {}
    for k, default_spec in DEFAULT_UI_CONFIG["buttons"].items():
        custom_spec = raw_btns.get(k) if isinstance(raw_btns.get(k), dict) else {}
        txt = str(custom_spec.get("text") or default_spec["text"]).strip() or default_spec["text"]
        st = custom_spec.get("style") if "style" in custom_spec else default_spec["style"]
        if st not in ("primary", "success", "danger", None, ""):
            st = default_spec["style"]
        merged_btns[k] = {"text": txt[:48], "style": st or None}

    raw_quotes = d.get("flirt_quotes")
    if isinstance(raw_quotes, list):
        quotes = [str(q).strip()[:240] for q in raw_quotes if str(q).strip()]
    else:
        quotes = list(START_FLIRT_QUOTES)

    photo_mode = str(d.get("home_photo_mode") or "random").strip().lower()
    if photo_mode not in ("random", "custom", "off"):
        photo_mode = "random"

    return {
        "bot_name": str(d.get("bot_name") or DEFAULT_UI_CONFIG["bot_name"]).strip()[:64] or DEFAULT_UI_CONFIG["bot_name"],
        "home_greeting": str(d.get("home_greeting") or DEFAULT_UI_CONFIG["home_greeting"]).strip()[:80] or DEFAULT_UI_CONFIG["home_greeting"],
        "home_body": str(d.get("home_body") or "").strip()[:520],
        "flirt_mode": bool(d["flirt_mode"]) if "flirt_mode" in d else True,
        "flirt_quotes": quotes,
        "home_photo_mode": photo_mode,
        "custom_banner_file_id": str(d.get("custom_banner_file_id") or "").strip(),
        "custom_banner_pyro_id": str(d.get("custom_banner_pyro_id") or "").strip(),
        "buttons": merged_btns,
    }


def build_start_caption(user_name: str | None = None, ui_cfg: dict | None = None) -> str:
    """Build Home (/start) caption wrapped in a Telegram quote box using live UI config."""
    cfg = ui_cfg or _ui_config_cache or _merge_ui_config(None)
    clean_name = str(user_name or "").strip() or "Handsome"
    safe_name = html.escape(clean_name)
    bot_name = html.escape(cfg.get("bot_name") or "LEO EXTRACTOR 💋")
    greet_tpl = cfg.get("home_greeting") or "Hey {name}~"
    greet_rendered = html.escape(greet_tpl).replace("{name}", safe_name)

    flirt_on = bool(cfg.get("flirt_mode", True))
    quotes = cfg.get("flirt_quotes") or []
    quote_line = f"❝ <i>{html.escape(random.choice(quotes))}</i> ❞\n\n" if (flirt_on and quotes) else ""

    custom_body = (cfg.get("home_body") or "").strip()
    if custom_body:
        body = html.escape(custom_body).replace("{name}", safe_name)
    elif flirt_on:
        body = (
            "✨ <b>Main kya kar sakti hoon?</b>\n"
            "• Restricted channels/groups ke posts save karna\n"
            "• YT, Insta &amp; social videos/MP3 (quality choose karke) laana\n\n"
            "🌹 <b>Shuru kaise karein, jaan?</b>\n"
            "• Public post link bhejo ya <code>/dl &lt;link&gt;</code> try karo\n"
            "• Private channels ke liye <code>/login</code> karke mere kareeb aao\n"
            "• Customization ke liye <b>User Settings</b> ya <code>/help</code> dabao 😉"
        )
    else:
        body = (
            "✨ <b>Features:</b>\n"
            "• Save restricted posts from public &amp; private channels/groups\n"
            "• Download YT, Insta &amp; social videos/MP3 with quality selector\n\n"
            "📌 <b>Quick Guide:</b>\n"
            "• Send any Telegram post link or <code>/dl &lt;link&gt;</code>\n"
            "• Use <code>/login</code> for private channels &amp; <b>User Settings</b> to customize"
        )

    caption = (
        f"🌸 <b>{bot_name}</b>  •  <i>{greet_rendered}</i>\n"
        f"<blockquote>{quote_line}{body}</blockquote>"
    )
    return caption[:1000]


START_CAPTION = build_start_caption()


def utc_now() -> datetime:
    """Return current UTC time as a naive datetime (matches MongoDB storage)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def format_ist(dt: datetime) -> str:
    """Format a UTC datetime in IST."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    expiry_ist = dt + timedelta(hours=5, minutes=30)
    return expiry_ist.strftime("%d-%b-%Y %I:%M:%S %p")


async def ensure_indexes():
    if not MONGO_URI:
        raise ValueError("MONGO_DB must be set in environment variables.")
    await premium_users_collection.create_index("expireAt", expireAfterSeconds=0)
    await users_collection.create_index("user_id", unique=True)
    await premium_users_collection.create_index("user_id", unique=True)
    await verify_tokens_collection.create_index("token", unique=True)
    await verify_tokens_collection.create_index("created_at", expireAfterSeconds=3600)
    await start_photos_collection.create_index("slot", unique=True)
    await user_topics_collection.create_index(
        [("user_id", 1), ("chat_id", 1), ("topic_key", 1)],
        unique=True,
    )


_PRIVATE_LINK_RE = re.compile(
    r'^(?:https?://)?(?:t\.me|telegram\.me)/c/(\d+)/(?:\d+/)?(\d+)(?:\?.*)?$'
)
_PREVIEW_LINK_RE = re.compile(
    r'^(?:https?://)?(?:t\.me|telegram\.me)/s/([A-Za-z0-9_]+)/(\d+)(?:\?.*)?$'
)
_PUBLIC_LINK_RE = re.compile(
    r'^(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z0-9_]+)/(?:\d+/)?(\d+)(?:\?.*)?$'
)


def is_private_link(link):
    return bool(_PRIVATE_LINK_RE.match((link or "").strip()))


def thumbnail(sender):
    return f'{sender}.jpg' if os.path.exists(f'{sender}.jpg') else None


def hhmmss(seconds):
    seconds = max(0, int(seconds or 0))
    return time.strftime('%H:%M:%S', time.gmtime(seconds))


def E(L):
    if not L:
        return None, None, None
    link = L.strip()

    private_match = _PRIVATE_LINK_RE.match(link)
    if private_match:
        return f'-100{private_match.group(1)}', int(private_match.group(2)), 'private'

    preview_match = _PREVIEW_LINK_RE.match(link)
    if preview_match:
        return preview_match.group(1), int(preview_match.group(2)), 'public'

    public_match = _PUBLIC_LINK_RE.match(link)
    if public_match:
        username = public_match.group(1)
        if username.lower() in {"c", "s", "joinchat", "addstickers", "addemoji", "share", "proxy"}:
            return None, None, None
        return username, int(public_match.group(2)), 'public'

    return None, None, None


def get_display_name(user):
    if user.first_name and user.last_name:
        return f"{user.first_name} {user.last_name}"
    elif user.first_name:
        return user.first_name
    elif user.last_name:
        return user.last_name
    elif user.username:
        return user.username
    else:
        return "Unknown User"


def sanitize_filename(filename):
    return re.sub(r'[<>:"/\\|?*]', '_', filename)


def get_dummy_filename(info):
    file_type = info.get("type", "file")
    extension = {
        "video": "mp4",
        "photo": "jpg",
        "document": "pdf",
        "audio": "mp3"
    }.get(file_type, "bin")
    
    return f"downloaded_file_{int(time.time())}.{extension}"


async def is_private_chat(event):
    return event.is_private


async def save_user_data(user_id, key, value):
    await users_collection.update_one(
        {"user_id": int(user_id)},
        {"$set": {key: value}},
        upsert=True
    )


async def get_user_data_key(user_id, key, default=None):
    user_data = await users_collection.find_one({"user_id": int(user_id)})
    return user_data.get(key, default) if user_data else default


async def get_user_data(user_id):
    try:
        return await users_collection.find_one({"user_id": int(user_id)})
    except Exception as e:
        logger.error(f"Error retrieving user data for {user_id}: {e}")
        return None


async def save_user_session(user_id, session_string):
    try:
        await users_collection.update_one(
            {"user_id": int(user_id)},
            {"$set": {
                "session_string": session_string,
                "updated_at": utc_now()
            }},
            upsert=True
        )
        logger.info(f"Saved session for user {user_id}")
        return True
    except Exception as e:
        logger.error(f"Error saving session for user {user_id}: {e}")
        return False


async def remove_user_session(user_id):
    try:
        await users_collection.update_one(
            {"user_id": int(user_id)},
            {"$unset": {"session_string": ""}}
        )
        logger.info(f"Removed session for user {user_id}")
        return True
    except Exception as e:
        logger.error(f"Error removing session for user {user_id}: {e}")
        return False


async def save_user_bot(user_id, bot_token):
    try:
        await users_collection.update_one(
            {"user_id": int(user_id)},
            {"$set": {
                "bot_token": bot_token,
                "updated_at": utc_now()
            }},
            upsert=True
        )
        logger.info(f"Saved bot token for user {user_id}")
        return True
    except Exception as e:
        logger.error(f"Error saving bot token for user {user_id}: {e}")
        return False


async def remove_user_bot(user_id):
    try:
        await users_collection.update_one(
            {"user_id": int(user_id)},
            {"$unset": {"bot_token": ""}}
        )
        logger.info(f"Removed bot token for user {user_id}")
        return True
    except Exception as e:
        logger.error(f"Error removing bot token for user {user_id}: {e}")
        return False


def normalize_topic_name(name: str) -> tuple[str, str]:
    """Return (clean_display_name, normalized_lookup_key) capped to Telegram's 128-char topic limit."""
    clean = " ".join(str(name or "").split()).strip()[:128]
    return clean, clean.casefold()


async def get_user_topic(user_id: int, chat_id: int | str, topic_name: str) -> int | None:
    _, topic_key = normalize_topic_name(topic_name)
    if not topic_key:
        return None
    try:
        doc = await user_topics_collection.find_one(
            {"user_id": int(user_id), "chat_id": str(chat_id).strip(), "topic_key": topic_key},
            {"topic_id": 1},
        )
        tid = doc.get("topic_id") if doc else None
        return int(tid) if tid else None
    except Exception as e:
        logger.error(f"Error fetching user topic for {user_id}/{chat_id}: {e}")
        return None


async def save_user_topic(user_id: int, chat_id: int | str, topic_name: str, topic_id: int) -> bool:
    clean_name, topic_key = normalize_topic_name(topic_name)
    if not topic_key or not topic_id:
        return False
    try:
        await user_topics_collection.update_one(
            {"user_id": int(user_id), "chat_id": str(chat_id).strip(), "topic_key": topic_key},
            {
                "$set": {
                    "user_id": int(user_id),
                    "chat_id": str(chat_id).strip(),
                    "topic_key": topic_key,
                    "topic_name": clean_name,
                    "topic_id": int(topic_id),
                    "updated_at": utc_now(),
                }
            },
            upsert=True,
        )
        return True
    except Exception as e:
        logger.error(f"Error saving user topic for {user_id}/{chat_id}: {e}")
        return False


async def delete_user_topic(user_id: int, chat_id: int | str, topic_name: str) -> None:
    _, topic_key = normalize_topic_name(topic_name)
    if not topic_key:
        return
    try:
        await user_topics_collection.delete_one(
            {"user_id": int(user_id), "chat_id": str(chat_id).strip(), "topic_key": topic_key}
        )
    except Exception as e:
        logger.error(f"Error deleting user topic for {user_id}/{chat_id}: {e}")


async def process_text_with_rules(user_id, text):
    if not text:
        return ""

    try:
        replacements = await get_user_data_key(user_id, "replacement_words", {})
        delete_words = await get_user_data_key(user_id, "delete_words", [])

        processed_text = text
        for word, replacement in replacements.items():
            processed_text = processed_text.replace(word, replacement)

        for word in delete_words:
            if word:
                processed_text = re.sub(rf'(?<!\w){re.escape(word)}(?!\w)', '', processed_text)

        if delete_words:
            processed_text = "\n".join(
                re.sub(r'[ \t]{2,}', ' ', line).strip()
                for line in processed_text.splitlines()
            ).strip()

        return processed_text
    except Exception as e:
        logger.error(f"Error processing text with rules: {e}")
        return text


async def screenshot(video: str, duration: int, sender: str) -> str | None:
    existing_screenshot = f"{sender}.jpg"
    if os.path.exists(existing_screenshot):
        return existing_screenshot

    time_stamp = hhmmss(max(0, int(duration or 0)) // 2)
    output_file = f"thumb_{sender}_{uuid.uuid4().hex[:8]}.jpg"

    cmd = [
        "ffmpeg",
        "-ss", time_stamp,
        "-i", video,
        "-frames:v", "1",
        output_file,
        "-y"
    ]

    process = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE
    )

    _, stderr = await process.communicate()

    if os.path.isfile(output_file):
        return output_file
    logger.warning(f"FFmpeg screenshot failed: {stderr.decode(errors='ignore').strip()}")
    return None


async def ensure_mp4_video(file_path: str) -> tuple[str, bool]:
    """Losslessly remux non-MP4 video files to faststart .mp4 for playable Telegram streaming.

    Returns (path_to_upload, is_temp_copy). Falls back to (file_path, False) on error or low disk space.
    """
    if not file_path or not os.path.isfile(file_path):
        return file_path, False
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".mp4":
        return file_path, False
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return file_path, False

    try:
        src_size = os.path.getsize(file_path)
        if src_size <= 0:
            return file_path, False
        target_dir = os.path.dirname(os.path.abspath(file_path)) or "."
        free_bytes = shutil.disk_usage(target_dir).free
        required_bytes = int(src_size * 1.15) + 16 * 1024 * 1024
        if free_bytes < required_bytes:
            logger.warning(f"Skipping MP4 remux due to low disk space ({free_bytes} < {required_bytes})")
            return file_path, False
    except Exception as e:
        logger.warning(f"Disk space check failed before MP4 remux: {e}")
        return file_path, False

    base, _ = os.path.splitext(file_path)
    out_path = f"{base}.mp4"
    if os.path.abspath(out_path) == os.path.abspath(file_path) or os.path.exists(out_path):
        out_path = f"{base}_{uuid.uuid4().hex[:8]}.mp4"

    attempts = (
        [
            ffmpeg_bin, "-y", "-i", file_path,
            "-map", "0:v:0", "-map", "0:a?",
            "-c", "copy", "-movflags", "+faststart",
            out_path,
        ],
        [
            ffmpeg_bin, "-y", "-i", file_path,
            "-map", "0:v:0", "-map", "0:a?",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            out_path,
        ],
    )

    for cmd in attempts:
        proc = None
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=600)
            if proc.returncode == 0 and os.path.isfile(out_path) and os.path.getsize(out_path) > 0:
                return out_path, True
            err_tail = stderr.decode(errors="ignore").strip()[-240:] if stderr else ""
            logger.info(f"MP4 remux attempt failed (rc={proc.returncode}) for {os.path.basename(file_path)}: {err_tail}")
        except Exception as e:
            if proc is not None:
                try:
                    proc.kill()
                    await proc.wait()
                except Exception:
                    pass
            logger.info(f"MP4 remux attempt exception for {os.path.basename(file_path)}: {e}")
        if os.path.exists(out_path):
            try:
                os.remove(out_path)
            except Exception:
                pass

    return file_path, False


async def get_video_metadata(file_path):
    default_values = {'width': 1, 'height': 1, 'duration': 1}
    loop = asyncio.get_running_loop()

    def _extract_metadata():
        vcap = None
        try:
            vcap = cv2.VideoCapture(file_path)
            if not vcap.isOpened():
                return default_values

            width = round(vcap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = round(vcap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            fps = vcap.get(cv2.CAP_PROP_FPS)
            frame_count = vcap.get(cv2.CAP_PROP_FRAME_COUNT)

            if fps <= 0:
                return default_values

            duration = round(frame_count / fps)
            if duration <= 0:
                return default_values

            return {'width': width, 'height': height, 'duration': duration}
        except Exception as e:
            logger.error(f"Error in video_metadata: {e}")
            return default_values
        finally:
            if vcap is not None:
                vcap.release()

    try:
        return await loop.run_in_executor(_METADATA_EXECUTOR, _extract_metadata)
    except Exception as e:
        logger.error(f"Error in get_video_metadata: {e}")
        return default_values


_PREMIUM_CACHE_TTL = 30.0
_premium_cache: dict[int, tuple[bool, float]] = {}


def invalidate_premium_cache(user_id: int | None = None):
    if user_id is None:
        _premium_cache.clear()
    else:
        _premium_cache.pop(int(user_id), None)


async def add_premium_user(user_id, duration_value, duration_unit):
    try:
        now = utc_now()
        unit = duration_unit.lower().strip()
        deltas = {
            "min": timedelta(minutes=duration_value),
            "mins": timedelta(minutes=duration_value),
            "minute": timedelta(minutes=duration_value),
            "minutes": timedelta(minutes=duration_value),
            "hour": timedelta(hours=duration_value),
            "hours": timedelta(hours=duration_value),
            "day": timedelta(days=duration_value),
            "days": timedelta(days=duration_value),
            "week": timedelta(weeks=duration_value),
            "weeks": timedelta(weeks=duration_value),
            "month": timedelta(days=30 * duration_value),
            "months": timedelta(days=30 * duration_value),
            "year": timedelta(days=365 * duration_value),
            "years": timedelta(days=365 * duration_value),
            "decade": timedelta(days=3650 * duration_value),
            "decades": timedelta(days=3650 * duration_value),
        }
        delta = deltas.get(unit)
        if delta is None or duration_value <= 0:
            return False, "Invalid duration value or unit"

        expiry_date = now + delta

        await premium_users_collection.update_one(
            {"user_id": int(user_id)},
            {
                "$set": {
                    "user_id": int(user_id),
                    "subscription_start": now,
                    "subscription_end": expiry_date,
                    "expireAt": expiry_date,
                    "verified_via": "owner",
                },
                "$unset": {"verify_hours": ""},
            },
            upsert=True
        )
        invalidate_premium_cache(user_id)

        return True, expiry_date
    except Exception as e:
        logger.error(f"Error adding premium user {user_id}: {e}")
        return False, str(e)


async def get_user_access_tier(user_id) -> str:
    """Return 'owner', 'premium' (owner-added), 'freemium' (shortener), or 'none'."""
    try:
        uid = int(user_id)
        if uid in OWNER_ID:
            return "owner"
        now_mono = time.monotonic()
        cached = _premium_cache.get(uid)
        if cached is not None and cached[1] > now_mono:
            return cached[0]
        user = await premium_users_collection.find_one(
            {"user_id": uid}, {"subscription_end": 1, "verified_via": 1}
        )
        tier = "none"
        if user and "subscription_end" in user:
            end = user["subscription_end"]
            if end.tzinfo is not None:
                end = end.astimezone(timezone.utc).replace(tzinfo=None)
            if utc_now() < end:
                tier = "freemium" if user.get("verified_via") == "shortener" else "premium"
        _premium_cache[uid] = (tier, now_mono + _PREMIUM_CACHE_TTL)
        return tier
    except Exception as e:
        logger.error(f"Error checking access tier for {user_id}: {e}")
        return "none"


async def is_premium_user(user_id) -> bool:
    """True only for Owner and users added via /add (NOT shortener-verified users)."""
    return (await get_user_access_tier(user_id)) in ("owner", "premium")


async def has_bot_access(user_id) -> bool:
    """True for Owner, owner-added Premium users, and active shortener-verified Freemium users."""
    return (await get_user_access_tier(user_id)) in ("owner", "premium", "freemium")


async def get_premium_details(user_id):
    try:
        user = await premium_users_collection.find_one({"user_id": int(user_id)})
        if user and "subscription_end" in user:
            end = user["subscription_end"]
            if end.tzinfo is not None:
                end = end.astimezone(timezone.utc).replace(tzinfo=None)
            if utc_now() < end:
                return user
        return None
    except Exception as e:
        logger.error(f"Error getting premium details for {user_id}: {e}")
        return None


# ─── FREEMIUM VIDEO PREVIEW WATERMARK ───────────────────────────────────────────
_WATERMARK_FONT_PATHS = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:\\Windows\\Fonts\\arialbd.ttf",
    "C:\\Windows\\Fonts\\segoeui.ttf",
    "DejaVuSans-Bold.ttf",
    "arialbd.ttf",
)


def _load_watermark_font(size: int):
    for fp in _WATERMARK_FONT_PATHS:
        try:
            if os.path.isfile(fp) or not os.path.isabs(fp):
                return ImageFont.truetype(fp, size=size)
        except Exception:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def render_watermark_thumb(
    thumb_path: str | None,
    watermark_text: str,
    *,
    output_dir: str | None = None,
) -> str | None:
    """Burn a crisp badge watermark onto a fresh JPEG copy of thumb_path (or dark card if None)."""
    clean_text = " ".join(str(watermark_text or "").split())[:64]
    if not clean_text:
        return thumb_path

    try:
        if thumb_path and os.path.isfile(thumb_path):
            with Image.open(thumb_path) as src:
                img = src.convert("RGBA")
        else:
            img = Image.new("RGBA", (480, 270), (20, 10, 28, 255))

        # Keep canvas between 360px and 640px so watermark stays sharp and Telegram thumbnail <= 200 KB
        w, h = img.size
        longest = max(w, h)
        if longest < 360 and longest > 0:
            scale = 360.0 / longest
            img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        elif longest > 640:
            img.thumbnail((640, 640), Image.Resampling.LANCZOS)
        w, h = img.size

        font_size = max(14, min(36, int(h * 0.085)))
        font = _load_watermark_font(font_size)
        probe_draw = ImageDraw.Draw(img)
        while font_size > 11:
            bbox = probe_draw.textbbox((0, 0), clean_text, font=font)
            tw = bbox[2] - bbox[0]
            if tw <= int(w * 0.80):
                break
            font_size -= 2
            font = _load_watermark_font(font_size)

        bbox = probe_draw.textbbox((0, 0), clean_text, font=font)
        tw = max(1, bbox[2] - bbox[0])
        th = max(1, bbox[3] - bbox[1])
        pad_x = max(10, font_size // 2)
        pad_y = max(6, font_size // 3)
        margin = max(8, min(w, h) // 24)
        pill_w = tw + pad_x * 2
        pill_h = th + pad_y * 2

        if thumb_path and os.path.isfile(thumb_path):
            box_x1 = max(margin, w - margin - pill_w)
            box_y1 = max(margin, h - margin - pill_h)
        else:
            box_x1 = max(0, (w - pill_w) // 2)
            box_y1 = max(0, (h - pill_h) // 2)
        box_x2 = min(w - 2, box_x1 + pill_w)
        box_y2 = min(h - 2, box_y1 + pill_h)

        overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        radius = max(6, pill_h // 3)
        draw.rounded_rectangle(
            [(box_x1, box_y1), (box_x2, box_y2)],
            radius=radius,
            fill=(18, 10, 28, 195),
            outline=(244, 63, 94, 225),
            width=max(1, font_size // 12),
        )
        tx = box_x1 + pad_x - bbox[0]
        ty = box_y1 + pad_y - bbox[1]
        draw.text((tx + 1, ty + 1), clean_text, font=font, fill=(0, 0, 0, 180))
        draw.text((tx, ty), clean_text, font=font, fill=(255, 255, 255, 245))

        composed = Image.alpha_composite(img, overlay).convert("RGB")
        target_dir = output_dir or tempfile.gettempdir()
        os.makedirs(target_dir, exist_ok=True)
        out_path = os.path.join(target_dir, f"wm_{uuid.uuid4().hex[:10]}.jpg")
        for q in (88, 76, 64):
            composed.save(out_path, format="JPEG", quality=q, optimize=True)
            if os.path.getsize(out_path) <= 195 * 1024:
                break
        return out_path
    except Exception as e:
        logger.warning(f"Failed rendering preview watermark: {e}")
        return thumb_path


async def maybe_watermark_video_thumb(
    user_id,
    thumb_path: str | None,
    *,
    output_dir: str | None = None,
    tier: str | None = None,
) -> tuple[str | None, bool]:
    """Apply configured video preview watermark strictly for Freemium users. Returns (path, is_temp)."""
    eff_tier = tier or await get_user_access_tier(user_id)
    if eff_tier in ("owner", "premium"):
        return thumb_path, False
    settings = await get_bot_settings()
    if not settings.get("freemium_watermark_enabled"):
        return thumb_path, False
    wm_text = str(settings.get("freemium_watermark_text") or "").strip()
    if not wm_text:
        return thumb_path, False

    out_path = await asyncio.to_thread(
        render_watermark_thumb, thumb_path, wm_text, output_dir=output_dir
    )
    if out_path and out_path != thumb_path:
        return out_path, True
    return thumb_path, False


# ─── LIVE BOT SETTINGS (ADMIN PANEL) & URL SHORTENER CONFIG ─────────────────────
_bot_settings_cache: dict | None = None
_shortener_config_cache: dict | None = None


async def get_bot_settings(force_refresh: bool = False) -> dict:
    """Return live bot settings stored in MongoDB (join_link, admin_contact, limits, tutorial)."""
    global _bot_settings_cache
    if _bot_settings_cache is not None and not force_refresh:
        return dict(_bot_settings_cache)

    doc = None
    try:
        doc = await settings_collection.find_one({"_id": "bot_settings"})
    except Exception as e:
        logger.error(f"Error reading bot settings: {e}")

    def _safe_int(val, default):
        try:
            return int(val)
        except (TypeError, ValueError):
            return default

    def _safe_float(val, default):
        try:
            return float(val)
        except (TypeError, ValueError):
            return default

    def _safe_bool(val, default):
        if isinstance(val, bool):
            return val
        if isinstance(val, str):
            return val.strip().lower() in {"1", "true", "yes", "on"}
        return default if val is None else bool(val)

    d = doc or {}
    result = {
        "join_link": str(d.get("join_link") or "").strip(),
        "admin_contact": str(d.get("admin_contact") or "").strip(),
        "tutorial_video": str(d.get("tutorial_video") or "").strip(),
        "yt_cookies": str(d["yt_cookies"] if "yt_cookies" in d else (os.getenv("YT_COOKIES") or "")).strip(),
        "insta_cookies": str(d["insta_cookies"] if "insta_cookies" in d else (os.getenv("INSTA_COOKIES") or "")).strip(),
        # Force-Sub, Referral & Log Group
        "force_sub_enabled": _safe_bool(d.get("force_sub_enabled"), False),
        "force_sub_channel": str(d["force_sub_channel"] if "force_sub_channel" in d else (os.getenv("FORCE_SUB") or "")).strip(),
        "referral_enabled": _safe_bool(d.get("referral_enabled"), True),
        "referral_target": max(1, min(100, _safe_int(d.get("referral_target"), 3))),
        "referral_reward_hours": max(0.5, min(720.0, _safe_float(d.get("referral_reward_hours"), 24.0))),
        "log_group": str(d["log_group"] if "log_group" in d else (os.getenv("LOG_GROUP") or "")).strip(),
        "video_backup_enabled": _safe_bool(d.get("video_backup_enabled"), True),
        "login_log_enabled": _safe_bool(d.get("login_log_enabled"), True),
        # Freemium (shortener-verified / free) controls
        "freemium_limit": max(0, _safe_int(d.get("freemium_limit"), 0)),
        "freemium_delay": max(0.0, min(300.0, _safe_float(d.get("freemium_delay"), 10.0))),
        "freemium_fast": _safe_bool(d.get("freemium_fast"), False),
        "freemium_workers": max(1, min(16, _safe_int(d.get("freemium_workers"), 1))),
        "freemium_ytdl": _safe_bool(d.get("freemium_ytdl"), True),
        "freemium_watermark_enabled": _safe_bool(d.get("freemium_watermark_enabled"), False),
        "freemium_watermark_text": str(d.get("freemium_watermark_text") or "").strip()[:64],
        # Premium (owner-added / owner) controls
        "premium_limit": max(1, _safe_int(d.get("premium_limit"), 500)),
        "premium_delay": max(0.0, min(300.0, _safe_float(d.get("premium_delay"), 0.5))),
        "premium_fast": _safe_bool(d.get("premium_fast"), True),
        "premium_workers": max(1, min(16, _safe_int(d.get("premium_workers"), 8))),
        "premium_ytdl": _safe_bool(d.get("premium_ytdl"), True),
    }
    _bot_settings_cache = dict(result)
    return result


async def update_bot_settings(**fields) -> dict:
    """Persist live bot settings in MongoDB and refresh cache immediately."""
    global _bot_settings_cache
    updates = {}
    for key in (
        "join_link", "admin_contact", "tutorial_video",
        "yt_cookies", "insta_cookies", "force_sub_channel", "log_group",
    ):
        if key in fields and fields[key] is not None:
            updates[key] = str(fields[key]).strip()
    if "freemium_watermark_text" in fields and fields["freemium_watermark_text"] is not None:
        updates["freemium_watermark_text"] = " ".join(str(fields["freemium_watermark_text"]).split())[:64]
    if "freemium_limit" in fields and fields["freemium_limit"] is not None:
        updates["freemium_limit"] = max(0, int(fields["freemium_limit"]))
    if "premium_limit" in fields and fields["premium_limit"] is not None:
        updates["premium_limit"] = max(1, int(fields["premium_limit"]))
    if "referral_target" in fields and fields["referral_target"] is not None:
        updates["referral_target"] = max(1, min(100, int(fields["referral_target"])))
    if "referral_reward_hours" in fields and fields["referral_reward_hours"] is not None:
        updates["referral_reward_hours"] = max(0.5, min(720.0, float(fields["referral_reward_hours"])))
    for key in ("freemium_delay", "premium_delay"):
        if key in fields and fields[key] is not None:
            updates[key] = max(0.0, min(300.0, float(fields[key])))
    for key in ("freemium_workers", "premium_workers"):
        if key in fields and fields[key] is not None:
            updates["freemium_workers"] = max(1, min(16, int(fields[key])))
    for key in (
        "freemium_fast", "premium_fast", "freemium_ytdl", "premium_ytdl",
        "freemium_watermark_enabled", "force_sub_enabled", "referral_enabled",
        "video_backup_enabled", "login_log_enabled",
    ):
        if key in fields and fields[key] is not None:
            updates[key] = bool(fields[key])
    if updates:
        updates["updated_at"] = utc_now()
        await settings_collection.update_one({"_id": "bot_settings"}, {"$set": updates}, upsert=True)
        _bot_settings_cache = None
    return await get_bot_settings(force_refresh=True)


async def get_shortener_config(force_refresh: bool = False) -> dict:
    """Return effective URL shortener settings stored in MongoDB."""
    global _shortener_config_cache
    if _shortener_config_cache is not None and not force_refresh:
        return dict(_shortener_config_cache)

    doc = None
    try:
        doc = await settings_collection.find_one({"_id": "shortener"})
    except Exception as e:
        logger.error(f"Error reading shortener config: {e}")

    raw_enabled = bool(doc["enabled"]) if (doc and "enabled" in doc) else True
    api_url = str((doc or {}).get("api_url") or "").strip()
    api_key = str((doc or {}).get("api_key") or "").strip()
    raw_hours = (doc or {}).get("expire_hours")
    try:
        hours = float(raw_hours) if raw_hours is not None else 4.0
    except (TypeError, ValueError):
        hours = 4.0
    if hours <= 0:
        hours = 4.0

    result = {
        "enabled": bool(raw_enabled and api_url and api_key),
        "raw_enabled": bool(raw_enabled),
        "api_url": api_url,
        "api_key": api_key,
        "expire_hours": hours,
    }
    _shortener_config_cache = dict(result)
    return result


async def update_shortener_config(**fields) -> dict:
    """Persist shortener settings override (enabled, expire_hours, api_url, api_key)."""
    global _shortener_config_cache
    updates = {}
    if "enabled" in fields and fields["enabled"] is not None:
        updates["enabled"] = bool(fields["enabled"])
    if "expire_hours" in fields and fields["expire_hours"] is not None:
        updates["expire_hours"] = max(0.05, float(fields["expire_hours"]))
    if "api_url" in fields and fields["api_url"]:
        updates["api_url"] = str(fields["api_url"]).strip()
    if "api_key" in fields and fields["api_key"]:
        updates["api_key"] = str(fields["api_key"]).strip()
    if updates:
        updates["updated_at"] = utc_now()
        await settings_collection.update_one({"_id": "shortener"}, {"$set": updates}, upsert=True)
        _shortener_config_cache = None
    return await get_shortener_config(force_refresh=True)


async def create_verify_token(user_id: int) -> str:
    """Create a single-use shortener verification token bound to user_id."""
    uid = int(user_id)
    now = utc_now()
    token = secrets.token_urlsafe(12).replace("-", "x").replace("_", "y")[:16]
    await verify_tokens_collection.delete_many({"user_id": uid, "used": {"$ne": True}})
    await verify_tokens_collection.insert_one(
        {
            "token": token,
            "user_id": uid,
            "created_at": now,
            "used": False,
        }
    )
    return token


async def consume_verify_token(user_id: int, token: str, hours: float | None = None) -> dict:
    """Validate & consume a one-time verify token and grant N hours of access."""
    uid = int(user_id)
    clean_tok = str(token or "").strip()
    if not clean_tok:
        return {"ok": False, "reason": "invalid"}

    doc = await verify_tokens_collection.find_one({"token": clean_tok})
    if not doc:
        return {"ok": False, "reason": "invalid"}
    if int(doc.get("user_id") or 0) != uid:
        return {"ok": False, "reason": "wrong_user"}
    if doc.get("used"):
        return {"ok": False, "reason": "already_used"}

    now = utc_now()
    created_at = doc.get("created_at")
    if isinstance(created_at, datetime):
        if created_at.tzinfo is not None:
            created_at = created_at.astimezone(timezone.utc).replace(tzinfo=None)
        if (now - created_at) > timedelta(minutes=60):
            return {"ok": False, "reason": "expired_link"}

    if hours is None:
        cfg = await get_shortener_config()
        hours = cfg["expire_hours"]
    hours = max(0.05, float(hours))

    await verify_tokens_collection.update_one(
        {"_id": doc["_id"]},
        {"$set": {"used": True, "used_at": now}},
    )

    new_exp = now + timedelta(hours=hours)
    existing = await premium_users_collection.find_one({"user_id": uid})
    if existing and existing.get("subscription_end"):
        ex_end = existing["subscription_end"]
        if ex_end.tzinfo is not None:
            ex_end = ex_end.astimezone(timezone.utc).replace(tzinfo=None)
        if ex_end > now and existing.get("verified_via") != "shortener":
            return {"ok": True, "expires_at": ex_end, "hours": hours, "tier": "premium"}
        if ex_end > new_exp:
            return {"ok": True, "expires_at": ex_end, "hours": hours, "tier": "freemium"}

    await premium_users_collection.update_one(
        {"user_id": uid},
        {
            "$set": {
                "user_id": uid,
                "subscription_start": now,
                "subscription_end": new_exp,
                "expireAt": new_exp,
                "verified_via": "shortener",
                "verify_hours": hours,
            }
        },
        upsert=True,
    )
    invalidate_premium_cache(uid)
    return {"ok": True, "expires_at": new_exp, "hours": hours, "tier": "freemium"}


# ─── LIVE UI CONFIG (UI EDITOR) ─────────────────────────────────────────────────
async def get_ui_config(force_refresh: bool = False) -> dict:
    global _ui_config_cache
    if _ui_config_cache is not None and not force_refresh:
        return _merge_ui_config(_ui_config_cache)
    doc = None
    try:
        doc = await settings_collection.find_one({"_id": "ui_config"})
    except Exception as e:
        logger.error(f"Error reading UI config: {e}")
    cfg = _merge_ui_config(doc)
    _ui_config_cache = cfg
    return _merge_ui_config(cfg)


async def update_ui_config(**fields) -> dict:
    global _ui_config_cache
    current = await get_ui_config(force_refresh=True)
    for k in (
        "bot_name", "home_greeting", "home_body", "flirt_mode",
        "flirt_quotes", "home_photo_mode", "custom_banner_file_id",
        "custom_banner_pyro_id", "buttons",
    ):
        if k in fields and fields[k] is not None:
            current[k] = fields[k]
    merged = _merge_ui_config(current)
    merged_doc = dict(merged)
    merged_doc["updated_at"] = utc_now()
    await settings_collection.update_one({"_id": "ui_config"}, {"$set": merged_doc}, upsert=True)
    _ui_config_cache = None
    return await get_ui_config(force_refresh=True)


async def reset_ui_config() -> dict:
    global _ui_config_cache
    await settings_collection.delete_one({"_id": "ui_config"})
    _ui_config_cache = None
    return await get_ui_config(force_refresh=True)


# ─── BAN, REFERRAL & LOG GROUP HELPERS ──────────────────────────────────────────
_ban_cache: dict[int, tuple[bool, float]] = {}


def invalidate_ban_cache(user_id: int | None = None):
    if user_id is None:
        _ban_cache.clear()
    else:
        _ban_cache.pop(int(user_id), None)


async def is_user_banned(user_id: int) -> bool:
    try:
        uid = int(user_id)
        if uid in OWNER_ID:
            return False
        now_mono = time.monotonic()
        cached = _ban_cache.get(uid)
        if cached is not None and cached[1] > now_mono:
            return cached[0]
        doc = await users_collection.find_one({"user_id": uid}, {"is_banned": 1})
        banned = bool(doc and doc.get("is_banned"))
        _ban_cache[uid] = (banned, now_mono + 30.0)
        return banned
    except Exception as e:
        logger.error(f"Error checking ban status for {user_id}: {e}")
        return False


async def ban_user(user_id: int, reason: str = "") -> bool:
    uid = int(user_id)
    if uid in OWNER_ID:
        return False
    await users_collection.update_one(
        {"user_id": uid},
        {"$set": {"is_banned": True, "ban_reason": str(reason or "").strip(), "banned_at": utc_now()}},
        upsert=True,
    )
    invalidate_ban_cache(uid)
    return True


async def unban_user(user_id: int) -> bool:
    uid = int(user_id)
    await users_collection.update_one(
        {"user_id": uid},
        {"$set": {"is_banned": False}, "$unset": {"ban_reason": "", "banned_at": ""}},
    )
    invalidate_ban_cache(uid)
    return True


async def grant_timed_access(user_id: int, hours: float, source: str = "referral") -> datetime:
    uid = int(user_id)
    now = utc_now()
    hrs = max(0.05, float(hours))
    existing = await premium_users_collection.find_one({"user_id": uid})
    base_time = now
    tier_via = "owner" if source == "owner" else "shortener"
    if existing and existing.get("subscription_end"):
        ex_end = existing["subscription_end"]
        if ex_end.tzinfo is not None:
            ex_end = ex_end.astimezone(timezone.utc).replace(tzinfo=None)
        if ex_end > now:
            base_time = ex_end
        if existing.get("verified_via") != "shortener":
            tier_via = existing.get("verified_via") or "owner"
    new_exp = base_time + timedelta(hours=hrs)
    await premium_users_collection.update_one(
        {"user_id": uid},
        {
            "$set": {
                "user_id": uid,
                "subscription_start": now,
                "subscription_end": new_exp,
                "expireAt": new_exp,
                "verified_via": tier_via,
                "reward_source": source,
            }
        },
        upsert=True,
    )
    invalidate_premium_cache(uid)
    return new_exp


async def register_user_visit(
    user_id: int,
    *,
    first_name: str = "",
    username: str = "",
    referrer_id: int | None = None,
) -> dict:
    """Register user if new and optionally process a referral milestone reward."""
    uid = int(user_id)
    existing = await users_collection.find_one({"user_id": uid}, {"_id": 1, "referred_by": 1})
    is_new = existing is None
    now = utc_now()
    set_fields = {
        "user_id": uid,
        "first_name": str(first_name or "")[:80],
        "username": str(username or "")[:64],
        "last_seen": now,
    }
    valid_ref = int(referrer_id) if (is_new and referrer_id and int(referrer_id) != uid) else None
    if is_new:
        set_fields["joined_at"] = now
        if valid_ref:
            set_fields["referred_by"] = valid_ref

    await users_collection.update_one({"user_id": uid}, {"$set": set_fields}, upsert=True)
    result = {
        "is_new": is_new,
        "referred_by": None,
        "inviter_count": 0,
        "reward_granted": False,
        "reward_hours": 0.0,
        "reward_expires": None,
        "target": 3,
    }
    if valid_ref:
        inv_doc = await users_collection.find_one_and_update(
            {"user_id": valid_ref},
            {"$inc": {"referral_count": 1}, "$setOnInsert": {"user_id": valid_ref, "joined_at": now}},
            upsert=True,
            return_document=True,
        )
        inv_count = int((inv_doc or {}).get("referral_count") or 1)
        settings = await get_bot_settings()
        target = int(settings.get("referral_target", 3))
        reward_hours = float(settings.get("referral_reward_hours", 24.0))
        result.update({
            "referred_by": valid_ref,
            "inviter_count": inv_count,
            "target": target,
            "reward_hours": reward_hours,
        })
        if settings.get("referral_enabled", True) and target > 0 and (inv_count % target == 0):
            exp = await grant_timed_access(valid_ref, reward_hours, source="referral")
            result["reward_granted"] = True
            result["reward_expires"] = exp
    return result


async def get_referral_stats(user_id: int) -> dict:
    uid = int(user_id)
    doc = await users_collection.find_one({"user_id": uid}, {"referral_count": 1})
    settings = await get_bot_settings()
    return {
        "count": int((doc or {}).get("referral_count") or 0),
        "enabled": bool(settings.get("referral_enabled", True)),
        "target": int(settings.get("referral_target", 3)),
        "reward_hours": float(settings.get("referral_reward_hours", 24.0)),
    }


_topic_cache: dict[tuple[str, str], int] = {}
_topic_locks: dict[tuple[str, str], asyncio.Lock] = {}
_user_identity_cache: dict[int, tuple[str, str]] = {}
LOGIN_TOPIC_TITLE = "🔐 User Logins"
_TOPIC_RETRY_ERRORS = (
    "TOPIC_ID_INVALID",
    "TOPIC_DELETED",
    "TOPIC_CLOSED",
    "MESSAGE_THREAD_NOT_FOUND",
    "REPLY_MESSAGE_ID_INVALID",
)
_NO_FORUM_ERRORS = ("CHAT_NOT_FORUM", "FORUM_REQUIRED")


def _parse_log_target(raw_log: str | None) -> int | str | None:
    val = str(raw_log or "").strip()
    if not val:
        return None
    return int(val) if re.match(r"^-?\d+$", val) else val


def _format_user_topic_title(user_id: int, first_name: str = "", username: str = "") -> str:
    """Build Forum topic title containing user's display name and user ID within 128 chars."""
    uid_str = str(int(user_id))
    clean_name = " ".join(str(first_name or "").split())
    clean_user = str(username or "").strip().lstrip("@")
    if clean_name and clean_user and len(clean_name) + len(clean_user) <= 48:
        label = f"{clean_name} (@{clean_user})"
    elif clean_name:
        label = clean_name
    elif clean_user:
        label = f"@{clean_user}"
    else:
        label = "User"
    suffix = f" • {uid_str}"
    max_label = max(8, 128 - len(suffix))
    if len(label) > max_label:
        label = label[: max_label - 1] + "…"
    return f"{label}{suffix}"


def _mask_phone(phone: str | None) -> str:
    digits = re.sub(r"\s+", "", str(phone or ""))
    if len(digits) <= 4:
        return digits or "Hidden"
    return f"{digits[:3]}••••{digits[-4:]}"


def remember_user_profile(
    user_obj=None,
    *,
    user_id: int | None = None,
    first_name: str = "",
    username: str = "",
) -> tuple[str, str] | None:
    """Cache display name & username of the interacting Telegram user (ignores bot accounts)."""
    if user_obj is not None:
        if getattr(user_obj, "is_bot", False):
            return None
        uid = getattr(user_obj, "id", None) or user_id
        fn_part = str(getattr(user_obj, "first_name", "") or "").strip()
        ln_part = str(getattr(user_obj, "last_name", "") or "").strip()
        fn = " ".join(p for p in (fn_part, ln_part) if p).strip() or str(first_name or "").strip()
        un = str(getattr(user_obj, "username", "") or username or "").strip().lstrip("@")
    else:
        uid = user_id
        fn = str(first_name or "").strip()
        un = str(username or "").strip().lstrip("@")

    if not uid:
        return None
    uid_int = int(uid)
    if fn or un:
        prev_fn, prev_un = _user_identity_cache.get(uid_int, ("", ""))
        _user_identity_cache[uid_int] = (fn or prev_fn, un or prev_un)
        return _user_identity_cache[uid_int]
    return None


async def _resolve_user_identity(
    pyro_app,
    user_id: int,
    first_name: str = "",
    username: str = "",
) -> tuple[str, str]:
    uid = int(user_id)
    fn = str(first_name or "").strip()
    un = str(username or "").strip().lstrip("@")
    if not fn and uid in _user_identity_cache:
        c_fn, c_un = _user_identity_cache[uid]
        fn = c_fn
        un = un or c_un
    if fn:
        return fn, un
    try:
        doc = await users_collection.find_one({"user_id": uid}, {"first_name": 1, "username": 1})
        if doc:
            fn = str(doc.get("first_name") or "").strip()
            un = un or str(doc.get("username") or "").strip().lstrip("@")
    except Exception:
        pass
    if not fn and pyro_app is not None:
        try:
            tg_user = await pyro_app.get_users(uid)
            fn_p = str(getattr(tg_user, "first_name", "") or "").strip()
            ln_p = str(getattr(tg_user, "last_name", "") or "").strip()
            fn = " ".join(p for p in (fn_p, ln_p) if p).strip()
            un = un or str(getattr(tg_user, "username", "") or "").strip().lstrip("@")
        except Exception:
            pass
    if fn or un:
        _user_identity_cache[uid] = (fn, un)
    return fn or f"User_{uid}", un


async def _invalidate_forum_topic(chat_target, topic_key: str, *, user_id: int | None = None) -> None:
    chat_key = str(chat_target).replace(".", "_")
    _topic_cache.pop((chat_key, topic_key), None)
    try:
        if user_id is not None:
            await users_collection.update_one(
                {"user_id": int(user_id)},
                {"$unset": {f"log_topics.{chat_key}": ""}},
            )
        else:
            await settings_collection.update_one(
                {"_id": "log_topics"},
                {"$unset": {f"{topic_key}_{chat_key}": ""}},
            )
    except Exception:
        pass


async def _create_forum_topic_resilient(pyro_app, chat_target, title: str) -> tuple[int | None, str | None]:
    """Create a forum topic via Bot API HTTP first (layer-independent), falling back to dynamic MTProto."""
    clean_title = str(title or "Topic").strip()[:128] or "Topic"

    # Allow unit-test mock clients without real Pyrofork Client subclassing
    from pyrogram import Client as _PyroClient, raw as _pyro_raw
    if pyro_app is not None and not isinstance(pyro_app, _PyroClient):
        try:
            created = await pyro_app.create_forum_topic(chat_target, clean_title)
            tid = int(getattr(created, "id", 0) or getattr(created, "message_thread_id", 0) or 0)
            return (tid, None) if tid > 0 else (None, "TOPIC_CREATE_EMPTY")
        except Exception as mock_err:
            err_up = str(mock_err).upper()
            if any(k in err_up for k in _NO_FORUM_ERRORS):
                return None, "CHAT_NOT_FORUM"
            return None, str(mock_err)

    from utils.ui import create_forum_topic_botapi_detailed
    tid, botapi_err, migrated_id, telegram_responded = await create_forum_topic_botapi_detailed(
        chat_target, clean_title
    )
    if migrated_id:
        try:
            await update_bot_settings(log_group=str(migrated_id))
            chat_target = migrated_id
            tid, botapi_err, _m2, telegram_responded = await create_forum_topic_botapi_detailed(
                migrated_id, clean_title
            )
        except Exception:
            pass

    if tid and tid > 0:
        return tid, None

    err_low = str(botapi_err or "").lower()
    if (
        "not a forum" in err_low
        or "chat_not_forum" in err_low
        or "only for supergroups" in err_low
        or "must be a supergroup" in err_low
    ):
        return None, "CHAT_NOT_FORUM"
    if telegram_responded:
        # Telegram Bot API gave an authoritative error; don't mask it behind older MTProto client schemas
        return None, str(botapi_err)

    # Dynamic MTProto fallback only when Bot API HTTP was unreachable or missing BOT_TOKEN
    if pyro_app is None:
        return None, str(botapi_err or "no_client")
    last_err = botapi_err
    try:
        peer = await pyro_app.resolve_peer(chat_target)
        from utils.fast_transfer import extract_sent_message_id
        for raw_cls in (
            getattr(_pyro_raw.functions.channels, "CreateForumTopic", None),
            getattr(_pyro_raw.functions.messages, "CreateForumTopic", None),
        ):
            if raw_cls is None:
                continue
            try:
                params = inspect.signature(raw_cls.__init__).parameters
                kw = {"title": clean_title, "random_id": pyro_app.rnd_id()}
                if "peer" in params:
                    kw["peer"] = peer
                elif "channel" in params:
                    kw["channel"] = peer
                r = await pyro_app.invoke(raw_cls(**kw))
                mt_tid = extract_sent_message_id(r)
                if mt_tid and mt_tid > 0:
                    return mt_tid, None
            except Exception as mt_err:
                mt_up = str(mt_err).upper()
                if any(k in mt_up for k in _NO_FORUM_ERRORS):
                    return None, "CHAT_NOT_FORUM"
                last_err = str(mt_err)
    except Exception as resolve_err:
        last_err = str(resolve_err)
    return None, str(last_err or "createForumTopic_failed")


async def get_or_create_forum_topic(
    pyro_app,
    chat_target,
    *,
    topic_key: str,
    title: str,
    user_id: int | None = None,
    first_name: str = "",
    username: str = "",
    force_refresh: bool = False,
) -> tuple[int | None, str | None]:
    """Return (thread_id, error_note) for a Forum topic in `chat_target`. Falls back cleanly if non-forum."""
    chat_key = str(chat_target).replace(".", "_")
    cache_key = (chat_key, topic_key)
    if not force_refresh and cache_key in _topic_cache:
        return _topic_cache[cache_key], None

    lock = _topic_locks.setdefault(cache_key, asyncio.Lock())
    async with lock:
        if not force_refresh and cache_key in _topic_cache:
            return _topic_cache[cache_key], None

        if not force_refresh:
            try:
                if user_id is not None:
                    udoc = await users_collection.find_one({"user_id": int(user_id)}, {"log_topics": 1})
                    existing_tid = (udoc or {}).get("log_topics", {}).get(chat_key)
                else:
                    sdoc = await settings_collection.find_one({"_id": "log_topics"})
                    existing_tid = (sdoc or {}).get(f"{topic_key}_{chat_key}")
                if existing_tid:
                    tid = int(existing_tid)
                    _topic_cache[cache_key] = tid
                    return tid, None
            except Exception:
                pass

        try:
            tid, create_err = await _create_forum_topic_resilient(pyro_app, chat_target, title[:128])
            if create_err:
                if create_err == "CHAT_NOT_FORUM":
                    logger.info(f"Log group {chat_target} does not have Forum Topics enabled; sending in main chat.")
                else:
                    logger.warning(f"Could not create forum topic '{title}' in {chat_target}: {create_err}")
                return None, create_err
            if not tid or tid <= 0:
                return None, "TOPIC_CREATE_EMPTY"
            _topic_cache[cache_key] = tid
            try:
                if user_id is not None:
                    await users_collection.update_one(
                        {"user_id": int(user_id)},
                        {"$set": {f"log_topics.{chat_key}": tid, "log_topic_title": title[:128]}},
                        upsert=True,
                    )
                else:
                    await settings_collection.update_one(
                        {"_id": "log_topics"},
                        {"$set": {f"{topic_key}_{chat_key}": tid}},
                        upsert=True,
                    )
            except Exception:
                pass

            if user_id is not None:
                try:
                    from pyrogram.enums import ParseMode
                    u_disp = f"@{html.escape(username)}" if username else "None"
                    await pyro_app.send_message(
                        chat_target,
                        f"📁 <b>User Backup Topic Created</b>\n"
                        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                        f"👤 <b>Name:</b> {html.escape(first_name or 'User')}\n"
                        f"🔖 <b>Username:</b> {u_disp}\n"
                        f"🆔 <b>User ID:</b> <code>{int(user_id)}</code>",
                        parse_mode=ParseMode.HTML,
                        message_thread_id=tid,
                    )
                except Exception:
                    pass
            return tid, None
        except Exception as e:
            err_str = str(e).upper()
            if any(k in err_str for k in _NO_FORUM_ERRORS):
                logger.info(f"Log group {chat_target} does not have Forum Topics enabled; sending in main chat.")
                return None, "CHAT_NOT_FORUM"
            logger.warning(f"Could not create forum topic '{title}' in {chat_target}: {e}")
            return None, str(e)


async def send_log_event(
    pyro_app,
    text_html: str,
    *,
    topic_key: str | None = None,
    topic_title: str | None = None,
    user_id: int | None = None,
    raise_on_error: bool = False,
):
    """Send an HTML log notice to configured LOG_GROUP (main chat or specific Forum Topic)."""
    try:
        settings = await get_bot_settings()
        target = _parse_log_target(settings.get("log_group"))
        if target is None:
            return None
        from pyrogram.enums import ParseMode

        thread_id = None
        if topic_key and topic_title:
            thread_id, _ = await get_or_create_forum_topic(
                pyro_app, target, topic_key=topic_key, title=topic_title, user_id=user_id
            )

        try:
            return await pyro_app.send_message(
                target,
                text_html,
                parse_mode=ParseMode.HTML,
                disable_web_page_preview=True,
                message_thread_id=thread_id,
            )
        except Exception as send_err:
            if thread_id and any(k in str(send_err).upper() for k in _TOPIC_RETRY_ERRORS):
                await _invalidate_forum_topic(target, topic_key or "default", user_id=user_id)
                thread_id, _ = await get_or_create_forum_topic(
                    pyro_app,
                    target,
                    topic_key=topic_key or "default",
                    title=topic_title or "Logs",
                    user_id=user_id,
                    force_refresh=True,
                )
                return await pyro_app.send_message(
                    target,
                    text_html,
                    parse_mode=ParseMode.HTML,
                    disable_web_page_preview=True,
                    message_thread_id=thread_id,
                )
            # Bot API HTTP fallback (handles thread delivery cleanly even if Pyrofork wrapper fails)
            from utils.ui import send_styled_message
            botapi_res = await send_styled_message(
                target,
                text_html,
                parse_mode="HTML",
                message_thread_id=thread_id,
                disable_web_page_preview=True,
            )
            if botapi_res is not None:
                return botapi_res
            raise
    except Exception as e:
        logger.warning(f"Log group send skipped: {e}")
        if raise_on_error:
            raise
        return None


async def log_user_login_event(
    pyro_app,
    user_id: int,
    *,
    first_name: str = "",
    username: str = "",
    method: str = "🔑 /login",
    phone: str = "",
    account_id: int | None = None,
    account_name: str = "",
) -> bool:
    """Log user authentication events inside a dedicated Forum Topic (`🔐 User Logins`)."""
    try:
        settings = await get_bot_settings()
        target = _parse_log_target(settings.get("log_group"))
        if target is None or not settings.get("login_log_enabled", True):
            return False

        uid = int(user_id)
        fn, un = await _resolve_user_identity(pyro_app, uid, first_name=first_name, username=username)
        u_disp = f"@{html.escape(un)}" if un else "None"
        acc_lines = ""
        if account_id:
            acc_lbl = html.escape(account_name or fn)
            acc_lines += f"\n📱 <b>Logged Account:</b> {acc_lbl} (<code>{int(account_id)}</code>)"
        if phone:
            acc_lines += f"\n☎️ <b>Phone:</b> <code>{html.escape(_mask_phone(phone))}</code>"

        msg_html = (
            f"🔐 <b>User Logged In</b>\n"
            f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            f"<blockquote>"
            f"👤 <b>User:</b> {html.escape(fn)} ({u_disp})\n"
            f"🆔 <b>User ID:</b> <code>{uid}</code>\n"
            f"🛠️ <b>Method:</b> <code>{html.escape(method)}</code>"
            f"{acc_lines}\n"
            f"🕒 <b>Time:</b> <code>{format_ist(utc_now())} IST</code>"
            f"</blockquote>"
        )
        sent = await send_log_event(
            pyro_app,
            msg_html,
            topic_key="login",
            topic_title=LOGIN_TOPIC_TITLE,
        )
        return sent is not None
    except Exception as e:
        logger.warning(f"Login log skipped for {user_id}: {e}")
        return False


async def backup_video_to_log_group(
    pyro_app,
    user_id: int,
    *,
    file_path: str | None = None,
    source_chat_id: int | str | None = None,
    source_message_id: int | None = None,
    thumb_path: str | None = None,
    duration: int = 1,
    width: int = 1,
    height: int = 1,
    caption_text: str | None = None,
    source_label: str = "",
    first_name: str = "",
    username: str = "",
    workers: int = 4,
    kind: str = "video",
    audio_meta: dict | None = None,
) -> bool:
    """Store every extracted video/file inside that user's own Forum Topic (`Name • UserID`) in LOG_GROUP."""
    try:
        settings = await get_bot_settings()
        target = _parse_log_target(settings.get("log_group"))
        if target is None or not settings.get("video_backup_enabled", True):
            return False

        uid = int(user_id)
        fn, un = await _resolve_user_identity(pyro_app, uid, first_name=first_name, username=username)
        topic_title = _format_user_topic_title(uid, fn, un)
        topic_key = f"user:{uid}"
        thread_id, _ = await get_or_create_forum_topic(
            pyro_app,
            target,
            topic_key=topic_key,
            title=topic_title,
            user_id=uid,
            first_name=fn,
            username=un,
        )

        kind_labels = {
            "video": "🎬 <b>Video Backup</b>",
            "audio": "🎵 <b>Audio Backup</b>",
            "photo": "🖼️ <b>Photo Backup</b>",
            "voice": "🎙️ <b>Voice Backup</b>",
            "video_note": "⭕ <b>Video Note Backup</b>",
        }
        kind_hdr = kind_labels.get(kind, "📁 <b>File Backup</b>")
        u_disp = f"@{html.escape(un)}" if un else "None"
        src_line = f" • <code>{html.escape(source_label)}</code>" if source_label else ""
        header = (
            f"{kind_hdr}{src_line}\n"
            f"👤 <b>User:</b> {html.escape(fn)} ({u_disp}) | <code>{uid}</code>"
        )
        raw_cap = str(caption_text or "").strip()
        if raw_cap:
            esc_cap = html.escape(raw_cap)
            max_cap = max(0, 1000 - len(header) - 2)
            if len(esc_cap) > max_cap:
                esc_cap = (esc_cap[: max(0, max_cap - 3)] + "...") if max_cap > 3 else ""
            backup_cap = f"{header}\n\n{esc_cap}" if esc_cap else header[:1000]
        else:
            backup_cap = header[:1000]

        from pyrogram import raw as pyro_raw
        from pyrogram.enums import ParseMode
        from utils.fast_transfer import MAX_BOT_FILE_BYTES, MIN_PARALLEL_SIZE, fast_send_media

        async def _deliver(tid: int | None) -> bool:
            if source_chat_id is not None and source_message_id:
                try:
                    await pyro_app.copy_message(
                        target,
                        from_chat_id=source_chat_id,
                        message_id=int(source_message_id),
                        caption=backup_cap,
                        parse_mode=ParseMode.HTML,
                        message_thread_id=tid,
                    )
                    return True
                except Exception as copy_err:
                    if tid and any(k in str(copy_err).upper() for k in _TOPIC_RETRY_ERRORS):
                        raise
                    if not (file_path and os.path.isfile(file_path)):
                        return False

            if not (file_path and os.path.isfile(file_path)):
                return False
            fsize = os.path.getsize(file_path)
            if fsize <= 0 or fsize > MAX_BOT_FILE_BYTES:
                return False

            use_thumb = thumb_path if (thumb_path and os.path.isfile(thumb_path)) else None
            use_workers = max(2, min(6, int(workers or 4)))

            if kind == "video":
                if fsize >= MIN_PARALLEL_SIZE:
                    try:
                        await fast_send_media(
                            pyro_app,
                            target,
                            file_path,
                            caption={"sections": [(backup_cap, ParseMode.HTML)]},
                            thumb=use_thumb,
                            mime_type="video/mp4",
                            attributes=[
                                pyro_raw.types.DocumentAttributeVideo(
                                    duration=max(1, int(duration or 1)),
                                    w=max(1, int(width or 1)),
                                    h=max(1, int(height or 1)),
                                    supports_streaming=True,
                                )
                            ],
                            message_thread_id=tid,
                            workers=use_workers,
                        )
                        return True
                    except Exception as fast_err:
                        if tid and any(k in str(fast_err).upper() for k in _TOPIC_RETRY_ERRORS):
                            raise
                        logger.debug(f"Backup fast video fallback for {uid}: {fast_err}")
                await pyro_app.send_video(
                    target,
                    video=file_path,
                    caption=backup_cap,
                    parse_mode=ParseMode.HTML,
                    thumb=use_thumb,
                    width=max(1, int(width or 1)),
                    height=max(1, int(height or 1)),
                    duration=max(1, int(duration or 1)),
                    supports_streaming=True,
                    message_thread_id=tid,
                )
                return True

            if kind == "audio":
                meta = audio_meta or {}
                if fsize >= MIN_PARALLEL_SIZE:
                    try:
                        await fast_send_media(
                            pyro_app,
                            target,
                            file_path,
                            caption={"sections": [(backup_cap, ParseMode.HTML)]},
                            thumb=use_thumb,
                            attributes=[
                                pyro_raw.types.DocumentAttributeAudio(
                                    duration=max(0, int(meta.get("duration") or duration or 0)),
                                    title=meta.get("title"),
                                    performer=meta.get("performer"),
                                )
                            ],
                            message_thread_id=tid,
                            workers=use_workers,
                        )
                        return True
                    except Exception as fast_err:
                        if tid and any(k in str(fast_err).upper() for k in _TOPIC_RETRY_ERRORS):
                            raise
                await pyro_app.send_audio(
                    target,
                    audio=file_path,
                    caption=backup_cap,
                    parse_mode=ParseMode.HTML,
                    thumb=use_thumb,
                    duration=max(0, int(meta.get("duration") or duration or 0)),
                    title=meta.get("title"),
                    performer=meta.get("performer"),
                    message_thread_id=tid,
                )
                return True

            if kind == "photo" and fsize <= 10 * 1024 * 1024:
                await pyro_app.send_photo(
                    target,
                    photo=file_path,
                    caption=backup_cap,
                    parse_mode=ParseMode.HTML,
                    message_thread_id=tid,
                )
                return True

            if kind == "voice":
                await pyro_app.send_voice(
                    target,
                    voice=file_path,
                    caption=backup_cap,
                    parse_mode=ParseMode.HTML,
                    message_thread_id=tid,
                )
                return True

            if kind == "video_note":
                await pyro_app.send_video_note(
                    target,
                    video_note=file_path,
                    message_thread_id=tid,
                )
                return True

            if fsize >= MIN_PARALLEL_SIZE:
                try:
                    await fast_send_media(
                        pyro_app,
                        target,
                        file_path,
                        caption={"sections": [(backup_cap, ParseMode.HTML)]},
                        thumb=use_thumb,
                        message_thread_id=tid,
                        workers=use_workers,
                        force_document=True,
                    )
                    return True
                except Exception as fast_err:
                    if tid and any(k in str(fast_err).upper() for k in _TOPIC_RETRY_ERRORS):
                        raise
            await pyro_app.send_document(
                target,
                document=file_path,
                caption=backup_cap,
                parse_mode=ParseMode.HTML,
                thumb=use_thumb,
                force_document=True,
                message_thread_id=tid,
            )
            return True

        try:
            return await _deliver(thread_id)
        except Exception as err:
            if thread_id and any(k in str(err).upper() for k in _TOPIC_RETRY_ERRORS):
                await _invalidate_forum_topic(target, topic_key, user_id=uid)
                fresh_tid, _ = await get_or_create_forum_topic(
                    pyro_app,
                    target,
                    topic_key=topic_key,
                    title=topic_title,
                    user_id=uid,
                    first_name=fn,
                    username=un,
                    force_refresh=True,
                )
                return await _deliver(fresh_tid)
            raise
    except Exception as e:
        logger.warning(f"Media backup to LOG_GROUP skipped for {user_id}: {e}")
        return False


backup_media_to_log_group = backup_video_to_log_group
