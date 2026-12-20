# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

import concurrent.futures
import time
import os
import re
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

START_BANNER_CHANNEL = "save_restricted_content_bots"
START_BANNER_MSG_ID = 796
START_CAPTION = (
    "Hi 👋 Welcome, Wanna intro...?\n\n"
    "✳️ I can save posts from channels or groups where forwarding is off. "
    "I can download videos/audio from YT, INSTA, ... social platforms\n"
    "✳️ Simply send the post link of a public channel. For private channels, "
    "do /login. Send /help to know more."
)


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
            {"$set": {
                "user_id": int(user_id),
                "subscription_start": now,
                "subscription_end": expiry_date,
                "expireAt": expiry_date
            }},
            upsert=True
        )

        return True, expiry_date
    except Exception as e:
        logger.error(f"Error adding premium user {user_id}: {e}")
        return False, str(e)


async def is_premium_user(user_id):
    try:
        uid = int(user_id)
        if uid in OWNER_ID:
            return True
        user = await premium_users_collection.find_one({"user_id": uid})
        if user and "subscription_end" in user:
            end = user["subscription_end"]
            if end.tzinfo is not None:
                end = end.astimezone(timezone.utc).replace(tzinfo=None)
            return utc_now() < end
        return False
    except Exception as e:
        logger.error(f"Error checking premium status for {user_id}: {e}")
        return False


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
