# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import os
import re
from dotenv import load_dotenv
load_dotenv()

# ════════════════════════════════════════════════════════════════════════════════
# ░ CORE ENVIRONMENT CONFIGURATION
# ════════════════════════════════════════════════════════════════════════════════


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


# ─── BOT / DATABASE CONFIG ──────────────────────────────────────────────────────
API_ID     = _parse_int(os.getenv("API_ID", ""), 0)
API_HASH   = os.getenv("API_HASH", "").strip()
BOT_TOKEN  = os.getenv("BOT_TOKEN", "").strip()
MONGO_DB   = os.getenv("MONGO_DB", "").strip()
DB_NAME    = os.getenv("DB_NAME", "telegram_downloader").strip() or "telegram_downloader"

# ─── OWNER / SECURITY KEYS ──────────────────────────────────────────────────────
OWNER_ID   = _parse_owner_ids(os.getenv("OWNER_ID", ""))  # space- or comma-separated list
MASTER_KEY = os.getenv("MASTER_KEY", "").strip()  # required for session encryption
IV_KEY     = os.getenv("IV_KEY", "").strip()  # PBKDF2 salt for key derivation (keep secret & constant)
