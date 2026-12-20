# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import os
import re
from dotenv import load_dotenv
load_dotenv()

# ════════════════════════════════════════════════════════════════════════════════
# ░ CONFIGURATION SETTINGS
# ════════════════════════════════════════════════════════════════════════════════

# VPS --- FILL COOKIES 🍪 in """ ... """
INST_COOKIES = """
# write up here insta cookies
"""

YTUB_COOKIES = """
# write here yt cookies
"""


def _parse_int(value, default=0):
    value = str(value).strip()
    if not value:
        return default
    return int(value)


def _parse_owner_ids(raw):
    raw = (raw or "").strip()
    if not raw:
        return []
    return [int(x) for x in re.split(r"[,\s]+", raw) if x]


def _clean_cookies(raw):
    if not raw:
        return ""
    lines = [line for line in raw.splitlines() if line.strip() and not line.strip().startswith("#")]
    return raw.strip() if lines else ""


# ─── BOT / DATABASE CONFIG ──────────────────────────────────────────────────────
API_ID       = _parse_int(os.getenv("API_ID", ""), 0)
API_HASH     = os.getenv("API_HASH", "").strip()
BOT_TOKEN    = os.getenv("BOT_TOKEN", "").strip()
MONGO_DB     = os.getenv("MONGO_DB", "").strip()
DB_NAME      = os.getenv("DB_NAME", "telegram_downloader").strip() or "telegram_downloader"

# ─── OWNER / CONTROL SETTINGS ───────────────────────────────────────────────────
OWNER_ID     = _parse_owner_ids(os.getenv("OWNER_ID", ""))  # space- or comma-separated list
STRING       = os.getenv("STRING", "").strip() or None  # optional session string
LOG_GROUP    = _parse_int(os.getenv("LOG_GROUP", ""), 0)
FORCE_SUB    = _parse_int(os.getenv("FORCE_SUB", ""), 0)

# ─── SECURITY KEYS ──────────────────────────────────────────────────────────────
MASTER_KEY   = os.getenv("MASTER_KEY", "").strip()  # required for session encryption
IV_KEY       = os.getenv("IV_KEY", "").strip()  # PBKDF2 salt for key derivation (keep secret & constant)

# ─── COOKIES HANDLING ───────────────────────────────────────────────────────────
YT_COOKIES    = _clean_cookies(os.getenv("YT_COOKIES", YTUB_COOKIES))
INSTA_COOKIES = _clean_cookies(os.getenv("INSTA_COOKIES", INST_COOKIES))

# ─── USAGE LIMITS ───────────────────────────────────────────────────────────────
FREEMIUM_LIMIT = _parse_int(os.getenv("FREEMIUM_LIMIT", "0"), 0)
PREMIUM_LIMIT  = _parse_int(os.getenv("PREMIUM_LIMIT", "500"), 500)

# ─── UI / LINKS ─────────────────────────────────────────────────────────────────
JOIN_LINK     = os.getenv("JOIN_LINK", "").strip()
ADMIN_CONTACT = os.getenv("ADMIN_CONTACT", "").strip()

# ─── URL SHORTENER VERIFICATION (OPTIONAL) ─────────────────────────────────────
SHORTENER_ENABLED   = os.getenv("SHORTENER_ENABLED", "true").strip().lower() in {"1", "true", "yes", "on"}
SHORTENER_URL       = os.getenv("SHORTENER_URL", "").strip()
SHORTENER_API       = os.getenv("SHORTENER_API", "").strip()
TUTORIAL_VIDEO      = os.getenv("TUTORIAL_VIDEO", "").strip()
try:
    VERIFY_EXPIRE_HOURS = float(os.getenv("VERIFY_EXPIRE_HOURS", "4").strip() or "4")
except (TypeError, ValueError):
    VERIFY_EXPIRE_HOURS = 4.0

# ════════════════════════════════════════════════════════════════════════════════
# ░ DEVGAGAN
# ════════════════════════════════════════════════════════════════════════════════
