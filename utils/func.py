# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

import concurrent.futures
import html
import random
import time
import os
import re
import secrets
import uuid
import cv2
import logging
import asyncio
from datetime import datetime, timedelta, timezone
from motor.motor_asyncio import AsyncIOMotorClient
from config import MONGO_DB as MONGO_URI, DB_NAME, OWNER_ID

logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

VIDEO_EXTENSIONS = {"mp4", "mkv", "avi", "mov", "wmv", "flv", "webm", "mpeg", "mpg", "3gp"}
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


def build_start_caption(user_name: str | None = None) -> str:
    """Build Home (/start) caption wrapped in a Telegram quote box with a flirty quote."""
    quote = random.choice(START_FLIRT_QUOTES)
    clean_name = str(user_name or "").strip()
    greet = f"Hey {html.escape(clean_name)}" if clean_name else "Hey Handsome"
    return (
        f"🌸 <b>LEO EXTRACTOR 💋</b>  •  <i>{greet}~</i>\n"
        "<blockquote>"
        f"❝ <i>{quote}</i> ❞\n\n"
        "✨ <b>Main kya kar sakti hoon?</b>\n"
        "• Restricted channels/groups ke posts save karna\n"
        "• YT, Insta &amp; social videos/MP3 (quality choose karke) laana\n\n"
        "🌹 <b>Shuru kaise karein, jaan?</b>\n"
        "• Public post link bhejo ya <code>/dl &lt;link&gt;</code> try karo\n"
        "• Private channels ke liye <code>/login</code> karke mere kareeb aao\n"
        "• Customization ke liye <b>User Settings</b> ya <code>/help</code> dabao 😉"
        "</blockquote>"
    )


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
        # Freemium (shortener-verified / free) controls
        "freemium_limit": max(0, _safe_int(d.get("freemium_limit"), 0)),
        "freemium_delay": max(0.0, min(300.0, _safe_float(d.get("freemium_delay"), 10.0))),
        "freemium_fast": _safe_bool(d.get("freemium_fast"), False),
        "freemium_workers": max(1, min(16, _safe_int(d.get("freemium_workers"), 1))),
        "freemium_ytdl": _safe_bool(d.get("freemium_ytdl"), True),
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
    for key in ("join_link", "admin_contact", "tutorial_video", "yt_cookies", "insta_cookies"):
        if key in fields and fields[key] is not None:
            updates[key] = str(fields[key]).strip()
    if "freemium_limit" in fields and fields["freemium_limit"] is not None:
        updates["freemium_limit"] = max(0, int(fields["freemium_limit"]))
    if "premium_limit" in fields and fields["premium_limit"] is not None:
        updates["premium_limit"] = max(1, int(fields["premium_limit"]))
    for key in ("freemium_delay", "premium_delay"):
        if key in fields and fields[key] is not None:
            updates[key] = max(0.0, min(300.0, float(fields[key])))
    for key in ("freemium_workers", "premium_workers"):
        if key in fields and fields[key] is not None:
            updates[key] = max(1, min(16, int(fields[key])))
    for key in ("freemium_fast", "premium_fast", "freemium_ytdl", "premium_ytdl"):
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
