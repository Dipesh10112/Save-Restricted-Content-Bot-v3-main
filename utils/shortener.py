# URL Shortener Verification, Timed Access Pass & Admin Settings Panel Helpers
# Compatible with vplink.in, gplinks, shrinkme, and standard ?api=<KEY>&url=<DEST> APIs.

import html
import secrets
from urllib.parse import parse_qs, urlparse

import aiohttp
from pyrogram.types import InlineKeyboardButton as KB, InlineKeyboardMarkup as KM
from telethon import Button

from utils.func import create_verify_token, get_bot_settings, get_shortener_config

_BOT_USERNAME_CACHE: str = ""
HOUR_PRESETS = (1, 2, 4, 6, 12, 24, 48)


def is_valid_url(url: str) -> bool:
    if not url or any(ch.isspace() for ch in url):
        return False
    parsed = urlparse(url)
    return parsed.scheme in ("http", "https", "tg") and bool(parsed.netloc)


def format_hours_label(hours: float) -> str:
    """Render hour duration cleanly (e.g. '4 Hours' or '30 Mins')."""
    try:
        h = float(hours)
    except (TypeError, ValueError):
        h = 4.0
    if h >= 1.0:
        return f"{int(h)} Hour{'s' if h != 1 else ''}" if h.is_integer() else f"{h:.1f} Hours"
    mins = max(1, int(round(h * 60)))
    return f"{mins} Min{'s' if mins != 1 else ''}"


async def get_bot_username(client=None) -> str:
    global _BOT_USERNAME_CACHE
    if _BOT_USERNAME_CACHE:
        return _BOT_USERNAME_CACHE
    if client is not None:
        me_uname = getattr(getattr(client, "me", None), "username", None)
        if me_uname:
            _BOT_USERNAME_CACHE = str(me_uname).lstrip("@").strip()
            return _BOT_USERNAME_CACHE
        try:
            me = await client.get_me()
            if getattr(me, "username", None):
                _BOT_USERNAME_CACHE = str(me.username).lstrip("@").strip()
                return _BOT_USERNAME_CACHE
        except Exception as e:
            print(f"Could not fetch bot username for shortener deep-link: {e}", flush=True)
    return ""


async def shorten_url(destination_url: str, api_url: str = "", api_key: str = "") -> str:
    """Shorten destination_url via configured URL shortener API."""
    dest = str(destination_url or "").strip()
    if not dest:
        return ""

    if not api_url or not api_key:
        cfg = await get_shortener_config()
        api_url = api_url or cfg["api_url"]
        api_key = api_key or cfg["api_key"]

    if not api_url or not api_key:
        return ""

    alias = f"src{secrets.token_hex(4)}"
    attempt_params = [
        {"api": api_key, "url": dest, "alias": alias},
        {"api": api_key, "url": dest},
    ]

    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for params in attempt_params:
            try:
                async with session.get(api_url, params=params) as resp:
                    if resp.status != 200:
                        continue
                    raw_text = (await resp.text()).strip()
                    try:
                        data = await resp.json(content_type=None)
                    except Exception:
                        first_line = raw_text.splitlines()[0].strip() if raw_text else ""
                        if is_valid_url(first_line):
                            return first_line
                        continue

                    if isinstance(data, dict):
                        for container in (data, data.get("data")):
                            if not isinstance(container, dict):
                                continue
                            for key in ("shortenedUrl", "short_url", "shortlink", "url", "link"):
                                val = container.get(key)
                                if isinstance(val, str) and is_valid_url(val.strip()):
                                    return val.strip()
            except Exception as e:
                print(f"Shortener request failed ({api_url}): {e}", flush=True)
    return ""


async def _build_prompt_parts(
    client,
    user_id: int,
    user_name: str = "User",
    extra_notice: str = "",
) -> tuple[str, list[list[tuple[str, str]]]]:
    cfg = await get_shortener_config()
    settings = await get_bot_settings()
    join_link = settings.get("join_link", "")
    admin_contact = settings.get("admin_contact", "")
    tutorial_video = settings.get("tutorial_video", "")

    safe_name = html.escape(str(user_name or "User"))
    uid = int(user_id)
    rows: list[list[tuple[str, str]]] = []

    def _add_links():
        link_row = []
        if is_valid_url(join_link):
            link_row.append(("📢 Join Channel", join_link))
        if is_valid_url(admin_contact):
            link_row.append(("💬 Contact Admin", admin_contact))
        if link_row:
            rows.append(link_row)

    if not cfg.get("enabled"):
        _add_links()
        denied_text = (
            f"🚫 <b>Access Denied!</b>\n\n"
            f"Hello <b>{safe_name}</b> (<code>{uid}</code>),\n"
            f"This bot requires premium access.\n"
            f"📩 <i>Share your User ID (<code>{uid}</code>) with the admin to get access.</i>"
        )
        return denied_text, rows

    bot_username = await get_bot_username(client)
    hours_lbl = format_hours_label(cfg["expire_hours"])
    token = await create_verify_token(uid)
    deep_link = f"https://t.me/{bot_username}?start=verify_{token}" if bot_username else ""
    short_link = await shorten_url(deep_link, api_url=cfg["api_url"], api_key=cfg["api_key"]) if deep_link else ""

    notice_block = f"{extra_notice}\n\n" if extra_notice else ""
    if short_link:
        rows.append([(f"🔗 Verify Now ({hours_lbl} Access)", short_link)])
        if is_valid_url(tutorial_video):
            rows.append([("📺 How to Verify", tutorial_video)])
        _add_links()
        text = (
            f"{notice_block}"
            f"🔐 <b>Verification Required!</b>\n\n"
            f"Hello <b>{safe_name}</b> (<code>{uid}</code>),\n"
            f"Bot use karne ke liye niche diye gaye <b>Verify Now</b> link ko open karke verification complete karein.\n\n"
            f"⏳ <b>Access Validity:</b> <code>{hours_lbl}</code>\n"
            f"🔁 <i>{hours_lbl} complete hone ke baad access expire ho jayega aur aapko dobara verify karna hoga.</i>"
        )
        return text, rows

    if bot_username:
        rows.append([("🔄 Retry /start", f"https://t.me/{bot_username}")])
    _add_links()
    err_text = (
        f"{notice_block}"
        f"⚠️ <b>Verification Link Generate Nahi Ho Saka!</b>\n\n"
        f"Shortener server abhi respond nahi kar raha hai. Thodi der baad dubara <code>/start</code> bhejein ya Admin se contact karein."
    )
    return err_text, rows


async def build_generate_key_prompt(
    user_id: int,
    user_name: str = "User",
    extra_notice: str = "",
) -> tuple[str, KM]:
    """Fast /start prompt before calling the shortener API: shows a Generate Key button."""
    cfg = await get_shortener_config()
    settings = await get_bot_settings()
    join_link = settings.get("join_link", "")
    admin_contact = settings.get("admin_contact", "")
    hours_lbl = format_hours_label(cfg["expire_hours"])
    safe_name = html.escape(str(user_name or "User"))
    uid = int(user_id)

    rows = [[KB("🔑 Generate Key", callback_data="verify_gen_key")]]
    link_row = []
    if is_valid_url(join_link):
        link_row.append(KB("📢 Join Channel", url=join_link))
    if is_valid_url(admin_contact):
        link_row.append(KB("💬 Contact Admin", url=admin_contact))
    if link_row:
        rows.append(link_row)

    notice_block = f"{extra_notice}\n\n" if extra_notice else ""
    text = (
        f"{notice_block}"
        f"🔐 <b>Verification Required!</b>\n\n"
        f"Hello <b>{safe_name}</b> (<code>{uid}</code>),\n"
        f"Bot use karne ke liye pehle niche <b>Generate Key</b> button dabakar apna verification link banayein.\n\n"
        f"⏳ <b>Access Validity:</b> <code>{hours_lbl}</code>\n"
        f"🔁 <i>{hours_lbl} ke baad access expire hone par aapko dobara verify karna hoga.</i>"
    )
    return text, KM(rows)


async def build_verification_prompt(
    client,
    user_id: int,
    user_name: str = "User",
    extra_notice: str = "",
) -> tuple[str, KM | None]:
    text, rows = await _build_prompt_parts(client, user_id, user_name=user_name, extra_notice=extra_notice)
    kb = KM([[KB(lbl, url=url) for lbl, url in row] for row in rows]) if rows else None
    return text, kb


async def build_telethon_verification_prompt(
    client,
    user_id: int,
    user_name: str = "User",
    extra_notice: str = "",
) -> tuple[str, list | None]:
    text, rows = await _build_prompt_parts(client, user_id, user_name=user_name, extra_notice=extra_notice)
    buttons = [[Button.url(lbl, url) for lbl, url in row] for row in rows] if rows else None
    return text, buttons


def normalize_shortener_api_url(raw: str) -> str:
    """Normalize a website/domain/API URL into a clean shortener API endpoint."""
    val = str(raw or "").strip()
    if not val:
        return ""
    if not val.startswith(("http://", "https://")):
        val = f"https://{val.lstrip('/')}"
    parsed = urlparse(val)
    if not parsed.netloc or "." not in parsed.netloc:
        return ""
    path = (parsed.path or "").rstrip("/") or "/api"
    return f"{parsed.scheme}://{parsed.netloc}{path}"


def parse_shortener_site_input(raw_text: str) -> tuple[str, str]:
    """Parse site/API URL + optional API key from full sample API URL, 'site | key', or 'site key'."""
    text = str(raw_text or "").strip()
    if not text:
        return "", ""

    if "|" in text:
        left, right = text.split("|", 1)
        return normalize_shortener_api_url(left), right.strip()

    first_tok = text.split()[0]
    if "?" in first_tok:
        cand = first_tok if first_tok.startswith(("http://", "https://")) else f"https://{first_tok}"
        parsed = urlparse(cand)
        qs = parse_qs(parsed.query)
        api_key = ""
        for k in ("api", "token", "key", "api_key"):
            vals = qs.get(k)
            if vals and vals[0].strip():
                api_key = vals[0].strip()
                break
        api_url = normalize_shortener_api_url(f"{parsed.scheme}://{parsed.netloc}{parsed.path}")
        if api_url:
            return api_url, api_key

    parts = text.split(maxsplit=1)
    api_url = normalize_shortener_api_url(parts[0])
    api_key = parts[1].strip() if len(parts) > 1 else ""
    return api_url, api_key


def render_admin_settings_panel(settings: dict, shortener_cfg: dict, notice: str = "") -> tuple[str, KM]:
    """Build Owner Admin Settings dashboard (links, limits, tutorial video, shortener)."""
    join_link = settings.get("join_link") or "Not Set"
    admin_contact = settings.get("admin_contact") or "Not Set"
    tutorial_video = settings.get("tutorial_video") or "Not Set"
    free_lim = settings.get("freemium_limit", 0)
    prem_lim = settings.get("premium_limit", 500)
    sh_status = "🟢 ON" if shortener_cfg.get("enabled") else "🔴 OFF"
    sh_hrs = format_hours_label(shortener_cfg.get("expire_hours", 4.0))

    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"⚙️ <b>Admin Settings Panel</b>\n\n"
        f"📢 <b>Join Channel:</b> <code>{html.escape(join_link)}</code>\n"
        f"💬 <b>Admin Contact:</b> <code>{html.escape(admin_contact)}</code>\n"
        f"📺 <b>Tutorial Video:</b> <code>{html.escape(tutorial_video)}</code>\n"
        f"📥 <b>Freemium Limit:</b> <code>{free_lim}</code>\n"
        f"💎 <b>Premium Limit:</b> <code>{prem_lim}</code>\n"
        f"🔗 <b>URL Shortener:</b> {sh_status} (<code>{sh_hrs}</code>)\n\n"
        f"<i>Kisi bhi setting ko direct update karne ke liye neeche button dabaye:</i>"
    )

    kb = KM([
        [
            KB("📢 Join Link", callback_data="admin_cb:join_link"),
            KB("💬 Admin Contact", callback_data="admin_cb:admin_contact"),
        ],
        [
            KB("📥 Freemium Limit", callback_data="admin_cb:freemium_limit"),
            KB("💎 Premium Limit", callback_data="admin_cb:premium_limit"),
        ],
        [
            KB("📺 Tutorial Video", callback_data="admin_cb:tutorial_video"),
            KB("🔗 URL Shortener", callback_data="shortener_cb:panel"),
        ],
        [KB("❌ Close", callback_data="admin_cb:close")],
    ])
    return text, kb


def render_shortener_admin_panel(cfg: dict, notice: str = "") -> tuple[str, KM]:
    """Build Owner URL Shortener management text & inline buttons."""
    enabled = bool(cfg.get("enabled"))
    api_url = str(cfg.get("api_url") or "Not Set")
    key = str(cfg.get("api_key") or "")
    masked = f"{key[:6]}...{key[-4:]}" if len(key) > 10 else ("Set" if key else "Not Set")
    try:
        cur_hrs = float(cfg.get("expire_hours") or 4.0)
    except (TypeError, ValueError):
        cur_hrs = 4.0

    prefix = f"{notice}\n\n" if notice else ""
    missing_hint = ""
    if not (cfg.get("api_url") and cfg.get("api_key")):
        missing_hint = "\n⚠️ <i>Pehle <b>Change Site / API</b> se URL aur API Key set karein.</i>\n"

    text = (
        f"{prefix}"
        f"🔐 <b>URL Shortener &amp; Validity Panel</b>\n\n"
        f"📡 <b>Status:</b> {'🟢 ON' if enabled else '🔴 OFF'}\n"
        f"🌐 <b>Shortener API:</b> <code>{html.escape(api_url)}</code>\n"
        f"🔑 <b>API Key:</b> <code>{html.escape(masked)}</code>\n"
        f"⏳ <b>Access Validity:</b> <code>{format_hours_label(cur_hrs)}</code>\n"
        f"{missing_hint}\n"
        f"<i>Neeche buttons se shortener ON/OFF, website/API change, ya hours select karein:</i>"
    )

    toggle_lbl = "🔴 Turn OFF" if enabled else "🟢 Turn ON"
    row1 = [
        KB(toggle_lbl, callback_data="shortener_cb:toggle"),
        KB("🌐 Change Site / API", callback_data="shortener_cb:set_site"),
    ]

    def _hr_btn(h: float) -> KB:
        mark = "✅ " if abs(cur_hrs - float(h)) < 0.01 else ""
        lbl = f"{mark}{int(h)}h" if float(h).is_integer() else f"{mark}{h}h"
        return KB(lbl, callback_data=f"shortener_cb:hrs:{h:g}")

    row2 = [_hr_btn(h) for h in HOUR_PRESETS[:4]]
    row3 = [_hr_btn(h) for h in HOUR_PRESETS[4:]] + [KB("✏️ Custom Hrs", callback_data="shortener_cb:hrs_custom")]
    row4 = [
        KB("⚙️ Admin Settings", callback_data="admin_cb:panel"),
        KB("❌ Close", callback_data="shortener_cb:close"),
    ]
    return text, KM([row1, row2, row3, row4])
