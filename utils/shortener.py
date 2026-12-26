# URL Shortener Verification, Timed Access Pass & Admin Settings Panel Helpers
# Compatible with vplink.in, gplinks, shrinkme, and standard ?api=<KEY>&url=<DEST> APIs.

import html
import secrets
from urllib.parse import parse_qs, urlparse

import aiohttp

from config import OWNER_ID
from utils.func import (
    DEFAULT_UI_CONFIG,
    build_start_caption,
    create_verify_token,
    get_bot_settings,
    get_shortener_config,
    get_ui_config,
    has_bot_access,
)
from utils.ui import STYLE_DANGER, STYLE_PRIMARY, STYLE_SUCCESS, btn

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


def build_home_rows(user_id: int, settings: dict, ui_cfg: dict | None = None) -> list[list[dict]]:
    """Build standard /start Home inline buttons using live UI config."""
    btns_cfg = (ui_cfg or {}).get("buttons") or DEFAULT_UI_CONFIG["buttons"]
    defaults = DEFAULT_UI_CONFIG["buttons"]

    def _b_cfg(key: str) -> tuple[str, str | None]:
        spec = btns_cfg.get(key) or defaults[key]
        return str(spec.get("text") or defaults[key]["text"]), spec.get("style")

    join_link = settings.get("join_link", "")
    admin_contact = settings.get("admin_contact", "")

    login_txt, login_st = _b_cfg("login")
    help_txt, help_st = _b_cfg("help")
    set_txt, set_st = _b_cfg("settings")
    ref_txt, ref_st = _b_cfg("refer")
    ch_txt, ch_st = _b_cfg("channel")
    adm_txt, adm_st = _b_cfg("admin_contact")

    row2 = [btn(set_txt, callback_data="start_settings", style=set_st)]
    if settings.get("referral_enabled", True):
        row2.append(btn(ref_txt, callback_data="start_refer", style=ref_st))

    rows = [
        [
            btn(login_txt, callback_data="start_login", style=login_st),
            btn(help_txt, callback_data="start_help", style=help_st),
        ],
        row2,
    ]
    link_row = []
    if is_valid_url(join_link):
        link_row.append(btn(ch_txt, url=join_link, style=ch_st))
    if is_valid_url(admin_contact):
        link_row.append(btn(adm_txt, url=admin_contact, style=adm_st))
    if link_row:
        rows.append(link_row)
    if int(user_id) in OWNER_ID:
        rows.append([btn("⚙️ Admin Settings", callback_data="admin_cb:open", style=STYLE_PRIMARY)])
    return rows


async def build_home_screen(
    user_id: int,
    user_name: str = "Cutie",
    ui_cfg: dict | None = None,
) -> tuple[str, list[list[dict]]]:
    """Build the main /start Home screen (or shortener gate if unverified)."""
    uid = int(user_id)
    if not await has_bot_access(uid):
        cfg = await get_shortener_config()
        if cfg.get("enabled"):
            return await build_generate_key_prompt(uid, user_name=user_name)
    settings = await get_bot_settings()
    active_ui = ui_cfg or await get_ui_config()
    return build_start_caption(user_name, ui_cfg=active_ui), build_home_rows(uid, settings, ui_cfg=active_ui)


def _build_link_row(join_link: str, admin_contact: str) -> list[dict]:
    link_row = []
    if is_valid_url(join_link):
        link_row.append(btn("📢 Join Channel", url=join_link, style=STYLE_PRIMARY))
    if is_valid_url(admin_contact):
        link_row.append(btn("💋 Contact Admin", url=admin_contact, style=STYLE_DANGER))
    return link_row


async def _build_prompt_parts(
    client,
    user_id: int,
    user_name: str = "User",
    extra_notice: str = "",
) -> tuple[str, list[list[dict]]]:
    cfg = await get_shortener_config()
    settings = await get_bot_settings()
    join_link = settings.get("join_link", "")
    admin_contact = settings.get("admin_contact", "")
    tutorial_video = settings.get("tutorial_video", "")

    safe_name = html.escape(str(user_name or "Cutie"))
    uid = int(user_id)
    rows: list[list[dict]] = []

    link_row = _build_link_row(join_link, admin_contact)

    if not cfg.get("enabled"):
        if link_row:
            rows.append(link_row)
        denied_text = (
            f"💔 <b>Aww Sorry, {safe_name}…</b>\n"
            f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            f"<blockquote>"
            f"🔒 Tumhare paas abhi mera VIP pass nahi hai, jaan~ 😘\n"
            f"🆔 <b>User ID:</b> <code>{uid}</code>"
            f"</blockquote>\n\n"
            f"💌 <i>Admin ko apna User ID bhejkar access le lo, phir main poori tarah tumhari~ ✨</i>"
        )
        return denied_text, rows

    bot_username = await get_bot_username(client)
    hours_lbl = format_hours_label(cfg["expire_hours"])
    token = await create_verify_token(uid)
    deep_link = f"https://t.me/{bot_username}?start=verify_{token}" if bot_username else ""
    short_link = await shorten_url(deep_link, api_url=cfg["api_url"], api_key=cfg["api_key"]) if deep_link else ""

    notice_block = f"{extra_notice}\n\n" if extra_notice else ""
    if short_link:
        rows.append([btn(f"💋 Verify Now ({hours_lbl})", url=short_link, style=STYLE_SUCCESS)])
        if is_valid_url(tutorial_video):
            rows.append([btn("📺 How to Verify", url=tutorial_video, style=STYLE_PRIMARY)])
        if link_row:
            rows.append(link_row)
        text = (
            f"{notice_block}"
            f"💖 <b>Sirf Ek Chhota Sa Step, {safe_name}~</b>\n"
            f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            f"<i>Uff, itna cute chehra aur itni jaldi? Pehle apni verification poori kar lo, jaan 😘</i>\n\n"
            f"<blockquote>"
            f"🆔 <b>Your ID:</b> <code>{uid}</code>\n"
            f"⏳ <b>Romantic Pass Validity:</b> <code>{hours_lbl}</code>\n"
            f"✨ Niche <b>Verify Now</b> dabao aur seedha mere paas aa jao~"
            f"</blockquote>\n\n"
            f"🔁 <i>{hours_lbl} ke baad pass khatam hoga toh phir se milne aa jaana 😉</i>"
        )
        return text, rows

    if bot_username:
        rows.append([btn("🔄 Retry /start", url=f"https://t.me/{bot_username}", style=STYLE_SUCCESS)])
    if link_row:
        rows.append(link_row)
    err_text = (
        f"{notice_block}"
        f"🥺 <b>Oops Jaan! Link Ban Nahi Paaya…</b>\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<blockquote>"
        f"Shortener server abhi thoda nakhre dikha raha hai 💔\n"
        f"Thodi der baad dubara <code>/start</code> bhejo ya Admin se baat kar lo, baby~"
        f"</blockquote>"
    )
    return err_text, rows


async def build_generate_key_prompt(
    user_id: int,
    user_name: str = "User",
    extra_notice: str = "",
) -> tuple[str, list[list[dict]]]:
    """Fast /start prompt before calling the shortener API: shows a Generate Key button."""
    cfg = await get_shortener_config()
    settings = await get_bot_settings()
    join_link = settings.get("join_link", "")
    admin_contact = settings.get("admin_contact", "")
    hours_lbl = format_hours_label(cfg["expire_hours"])
    safe_name = html.escape(str(user_name or "Cutie"))
    uid = int(user_id)

    rows = [[btn("🔑 Generate Secret Key 💋", callback_data="verify_gen_key", style=STYLE_SUCCESS)]]
    link_row = _build_link_row(join_link, admin_contact)
    if link_row:
        rows.append(link_row)

    notice_block = f"{extra_notice}\n\n" if extra_notice else ""
    text = (
        f"{notice_block}"
        f"🔐 <b>Secret Pass Required, {safe_name}~</b> ✨\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<i>Hey cutie, mujhse baatein karne aur files paane ke liye pehle niche wali key bana lo na~ 😘</i>\n\n"
        f"<blockquote>"
        f"🆔 <b>Your ID:</b> <code>{uid}</code>\n"
        f"⏳ <b>Pass Duration:</b> <code>{hours_lbl}</code>\n"
        f"🌹 Button dabao aur bas 10 sec mein mere saath aa jao~"
        f"</blockquote>"
    )
    return text, rows


async def build_verification_prompt(
    client,
    user_id: int,
    user_name: str = "User",
    extra_notice: str = "",
) -> tuple[str, list[list[dict]]]:
    return await _build_prompt_parts(client, user_id, user_name=user_name, extra_notice=extra_notice)


async def build_telethon_verification_prompt(
    client,
    user_id: int,
    user_name: str = "User",
    extra_notice: str = "",
) -> tuple[str, list[list[dict]]]:
    return await _build_prompt_parts(client, user_id, user_name=user_name, extra_notice=extra_notice)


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


def render_admin_settings_panel(settings: dict, shortener_cfg: dict, notice: str = "") -> tuple[str, list[list[dict]]]:
    """Build Owner Admin Settings dashboard with colored buttons."""
    join_link = settings.get("join_link") or "Not Set"
    admin_contact = settings.get("admin_contact") or "Not Set"
    tutorial_video = settings.get("tutorial_video") or "Not Set"
    free_lim = settings.get("freemium_limit", 0)
    free_delay = settings.get("freemium_delay", 10.0)
    free_fast = "⚡ ON" if settings.get("freemium_fast") else "OFF"
    free_wm_on = bool(settings.get("freemium_watermark_enabled") and settings.get("freemium_watermark_text"))
    free_wm_badge = f"💧 {html.escape(settings['freemium_watermark_text'][:20])}" if free_wm_on else "OFF"
    prem_lim = settings.get("premium_limit", 500)
    prem_delay = settings.get("premium_delay", 0.5)
    prem_fast = "⚡ ON" if settings.get("premium_fast", True) else "OFF"
    sh_on = bool(shortener_cfg.get("enabled"))
    sh_status = "🟢 ON" if sh_on else "🔴 OFF"
    sh_hrs = format_hours_label(shortener_cfg.get("expire_hours", 4.0))
    yt_cookies_set = bool(settings.get("yt_cookies"))
    insta_cookies_set = bool(settings.get("insta_cookies"))
    fsub_on = bool(settings.get("force_sub_enabled"))
    fsub_ch = settings.get("force_sub_channel") or "Not Set"
    ref_on = bool(settings.get("referral_enabled", True))
    ref_tgt = int(settings.get("referral_target", 3))
    ref_hrs = float(settings.get("referral_reward_hours", 24.0))
    log_grp = settings.get("log_group") or "Not Set"
    vb_on = bool(settings.get("video_backup_enabled", True))
    ll_on = bool(settings.get("login_log_enabled", True))
    log_sub = f" ({'🎥 Backup' if vb_on else 'No Backup'} • {'🔐 Login Topic' if ll_on else 'No Login Log'})" if log_grp != "Not Set" else ""

    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"👑 <b>Admin Control Studio</b> ✨\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<i>Sab kuch tumhare ishaare pe chalta hai, boss~ 😉</i>\n\n"
        f"<blockquote>"
        f"📢 <b>Join Channel:</b> <code>{html.escape(join_link)}</code>\n"
        f"💬 <b>Admin Contact:</b> <code>{html.escape(admin_contact)}</code>\n"
        f"📺 <b>Tutorial Video:</b> <code>{html.escape(tutorial_video)}</code>\n"
        f"🔗 <b>URL Shortener:</b> {sh_status} (<code>{sh_hrs}</code>)\n"
        f"🔒 <b>Force-Sub:</b> {'🟢 ON' if fsub_on else '🔴 OFF'} (<code>{html.escape(fsub_ch)}</code>)\n"
        f"🎁 <b>Referral:</b> {'🟢 ON' if ref_on else '🔴 OFF'} (<code>{ref_tgt} invites → {format_hours_label(ref_hrs)}</code>)\n"
        f"🪵 <b>Log Group:</b> <code>{html.escape(log_grp)}</code>{log_sub}\n"
        f"🍪 <b>YT Cookies:</b> {'🟢 Set' if yt_cookies_set else '⚪ Not Set'}  •  "
        f"📸 <b>Insta Cookies:</b> {'🟢 Set' if insta_cookies_set else '⚪ Not Set'}"
        f"</blockquote>\n\n"
        f"🆓 <b>Freemium:</b> Limit <code>{free_lim}</code> • Delay <code>{free_delay:g}s</code> • Fast: <code>{free_fast}</code> • WM: <code>{free_wm_badge}</code>\n"
        f"💎 <b>Premium:</b> Limit <code>{prem_lim}</code> • Delay <code>{prem_delay:g}s</code> • Fast: <code>{prem_fast}</code>\n\n"
        f"<i>Niche colored buttons se direct update karein:</i>"
    )

    rows = [
        [
            btn("🎨 Live UI Editor", callback_data="ui_ed:panel", style=STYLE_SUCCESS),
        ],
        [
            btn("📢 Join Link", callback_data="admin_cb:join_link", style=STYLE_PRIMARY),
            btn("💬 Admin Contact", callback_data="admin_cb:admin_contact", style=STYLE_PRIMARY),
        ],
        [
            btn("📺 Tutorial Video", callback_data="admin_cb:tutorial_video", style=STYLE_PRIMARY),
            btn("🔗 URL Shortener", callback_data="shortener_cb:panel", style=STYLE_SUCCESS if sh_on else STYLE_DANGER),
        ],
        [
            btn("🔒 Force-Sub", callback_data="admin_cb:fsub_panel", style=STYLE_SUCCESS if fsub_on else STYLE_PRIMARY),
            btn("🎁 Referral", callback_data="admin_cb:ref_panel", style=STYLE_SUCCESS if ref_on else STYLE_PRIMARY),
        ],
        [
            btn("🪵 Log Group & Backup", callback_data="admin_cb:log_panel", style=STYLE_SUCCESS if log_grp != "Not Set" else STYLE_PRIMARY),
            btn("🍪 YT Cookies", callback_data="admin_cb:yt_cookies", style=STYLE_SUCCESS if yt_cookies_set else STYLE_PRIMARY),
        ],
        [
            btn("📸 Insta Cookies", callback_data="admin_cb:insta_cookies", style=STYLE_SUCCESS if insta_cookies_set else STYLE_PRIMARY),
        ],
        [
            btn("🆓 Freemium Controls", callback_data="tier_cb:freemium:panel", style=STYLE_PRIMARY),
            btn("💎 Premium Controls", callback_data="tier_cb:premium:panel", style=STYLE_SUCCESS),
        ],
        [
            btn("🔙 Back", callback_data="start_home", style=STYLE_PRIMARY),
            btn("❌ Close", callback_data="admin_cb:close", style=STYLE_DANGER),
        ],
    ]
    return text, rows


def render_log_group_panel(settings: dict, notice: str = "") -> tuple[str, list[list[dict]]]:
    log_grp = settings.get("log_group") or "Not Set"
    vb_on = bool(settings.get("video_backup_enabled", True))
    ll_on = bool(settings.get("login_log_enabled", True))
    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"🪵 <b>Log Group &amp; Backup Studio</b>\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<blockquote>"
        f"📢 <b>Log Group ID:</b> <code>{html.escape(log_grp)}</code>\n"
        f"🎥 <b>Video Backup (User Topics):</b> {'🟢 ON' if vb_on else '🔴 OFF'}\n"
        f"🔐 <b>Login Logs (Separate Topic):</b> {'🟢 ON' if ll_on else '🔴 OFF'}"
        f"</blockquote>\n\n"
        f"<i>Setup: Ek Forum Supergroup mein Topics ON karke Bot ko Admin (Manage Topics permission) banayein. Har user ke videos uske Name + ID ke topic mein backup honge, aur logins alag <b>🔐 User Logins</b> topic mein aayenge.</i>"
    )
    rows = [
        [
            btn("🪵 Set Log Group ID", callback_data="admin_cb:log_group", style=STYLE_PRIMARY),
            btn("🧪 Test Topics", callback_data="admin_cb:log_test", style=STYLE_PRIMARY),
        ],
        [
            btn(
                f"🎥 Video Backup: {'ON' if vb_on else 'OFF'}",
                callback_data="admin_cb:log_toggle_backup",
                style=STYLE_SUCCESS if vb_on else STYLE_DANGER,
            ),
            btn(
                f"🔐 Login Topic: {'ON' if ll_on else 'OFF'}",
                callback_data="admin_cb:log_toggle_login",
                style=STYLE_SUCCESS if ll_on else STYLE_DANGER,
            ),
        ],
        [
            btn("🔙 Back", callback_data="admin_cb:panel", style=STYLE_PRIMARY),
            btn("❌ Close", callback_data="admin_cb:close", style=STYLE_DANGER),
        ],
    ]
    return text, rows


def render_force_sub_panel(settings: dict, notice: str = "") -> tuple[str, list[list[dict]]]:
    enabled = bool(settings.get("force_sub_enabled"))
    channel = settings.get("force_sub_channel") or "Not Set"
    join_link = settings.get("join_link") or "Not Set"
    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"🔒 <b>Force-Subscribe Settings</b>\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<blockquote>"
        f"📡 <b>Status:</b> {'🟢 ON' if enabled else '🔴 OFF'}\n"
        f"📢 <b>Channel ID / @user:</b> <code>{html.escape(channel)}</code>\n"
        f"🔗 <b>Join Link:</b> <code>{html.escape(join_link)}</code>"
        f"</blockquote>\n\n"
        f"<i>Note: Bot ko target channel mein Admin banayein taaki membership check kaam kare.</i>"
    )
    rows = [
        [
            btn("🔴 Turn OFF" if enabled else "🟢 Turn ON", callback_data="admin_cb:fsub_toggle", style=STYLE_DANGER if enabled else STYLE_SUCCESS),
            btn("📢 Set Channel ID", callback_data="admin_cb:fsub_channel", style=STYLE_PRIMARY),
        ],
        [
            btn("🔗 Set Join Link", callback_data="admin_cb:join_link", style=STYLE_PRIMARY),
        ],
        [
            btn("🔙 Back", callback_data="admin_cb:panel", style=STYLE_PRIMARY),
            btn("❌ Close", callback_data="admin_cb:close", style=STYLE_DANGER),
        ],
    ]
    return text, rows


def render_referral_panel(settings: dict, notice: str = "") -> tuple[str, list[list[dict]]]:
    enabled = bool(settings.get("referral_enabled", True))
    target = int(settings.get("referral_target", 3))
    hrs = float(settings.get("referral_reward_hours", 24.0))
    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"🎁 <b>Referral Reward Controls</b>\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<blockquote>"
        f"📡 <b>Status:</b> {'🟢 ON' if enabled else '🔴 OFF'}\n"
        f"👥 <b>Invites Needed:</b> <code>{target}</code>\n"
        f"⏳ <b>Reward Access:</b> <code>{format_hours_label(hrs)}</code>"
        f"</blockquote>\n\n"
        f"<i>Har {target} naye users invite karne par user ko {format_hours_label(hrs)} free access milega.</i>"
    )
    rows = [
        [
            btn("🔴 Turn OFF" if enabled else "🟢 Turn ON", callback_data="admin_cb:ref_toggle", style=STYLE_DANGER if enabled else STYLE_SUCCESS),
        ],
        [
            btn(f"👥 Target ({target})", callback_data="admin_cb:ref_target", style=STYLE_PRIMARY),
            btn(f"⏳ Reward ({format_hours_label(hrs)})", callback_data="admin_cb:ref_hours", style=STYLE_PRIMARY),
        ],
        [
            btn("🔙 Back", callback_data="admin_cb:panel", style=STYLE_PRIMARY),
            btn("❌ Close", callback_data="admin_cb:close", style=STYLE_DANGER),
        ],
    ]
    return text, rows


def render_tier_panel(settings: dict, tier: str, notice: str = "") -> tuple[str, list[list[dict]]]:
    """Build live feature/speed control panel for 'freemium' or 'premium' tier."""
    is_prem = tier == "premium"
    title = "💎 Premium Tier Controls" if is_prem else "🆓 Freemium Tier Controls"
    desc = (
        "Owner &amp; /add VIP users ke liye settings"
        if is_prem
        else "URL Shortener verified / free users ke liye settings"
    )
    limit = settings.get(f"{tier}_limit", 500 if is_prem else 0)
    delay = settings.get(f"{tier}_delay", 0.5 if is_prem else 10.0)
    fast = bool(settings.get(f"{tier}_fast", is_prem))
    workers = settings.get(f"{tier}_workers", 8 if is_prem else 1)
    ytdl = bool(settings.get(f"{tier}_ytdl", True))
    wm_on = bool(settings.get("freemium_watermark_enabled", False))
    wm_txt = str(settings.get("freemium_watermark_text") or "").strip()

    wm_line = ""
    if not is_prem:
        wm_status = f"🟢 ON (<code>{html.escape(wm_txt)}</code>)" if (wm_on and wm_txt) else (
            f"🔴 OFF (<code>{html.escape(wm_txt)}</code>)" if wm_txt else "⚪ Not Set"
        )
        wm_line = f"\n💧 <b>Preview Watermark:</b> {wm_status}"

    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"✨ <b>{title}</b>\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<i>{desc}</i>\n\n"
        f"<blockquote>"
        f"📥 <b>Batch Limit:</b> <code>{limit}</code>\n"
        f"⏱ <b>Batch Delay:</b> <code>{delay:g}s</code>\n"
        f"⚡ <b>Parallel Speed:</b> {'🟢 ON' if fast else '🔴 OFF'}\n"
        f"🔀 <b>Workers:</b> <code>{workers}</code> <i>(1–16)</i>\n"
        f"🎬 <b>YT/Insta (/dl &amp; /adl):</b> {'🟢 ON' if ytdl else '🔴 OFF'}"
        f"{wm_line}"
        f"</blockquote>\n\n"
        f"<i>Live update karne ke liye button dabaye (no redeploy needed):</i>"
    )

    rows = [
        [
            btn("📥 Batch Limit", callback_data=f"tier_cb:{tier}:limit", style=STYLE_PRIMARY),
            btn("⏱ Batch Delay", callback_data=f"tier_cb:{tier}:delay", style=STYLE_PRIMARY),
        ],
        [
            btn(
                f"⚡ Fast: {'ON' if fast else 'OFF'}",
                callback_data=f"tier_cb:{tier}:toggle_fast",
                style=STYLE_SUCCESS if fast else STYLE_DANGER,
            ),
            btn(f"🔀 Workers ({workers})", callback_data=f"tier_cb:{tier}:workers", style=STYLE_PRIMARY),
        ],
        [
            btn(
                f"🎬 /dl & /adl: {'ON' if ytdl else 'OFF'}",
                callback_data=f"tier_cb:{tier}:toggle_ytdl",
                style=STYLE_SUCCESS if ytdl else STYLE_DANGER,
            ),
        ],
    ]
    if not is_prem:
        rows.append([
            btn(
                f"💧 Watermark: {'ON' if wm_on else 'OFF'}",
                callback_data="tier_cb:freemium:toggle_wm",
                style=STYLE_SUCCESS if wm_on else STYLE_DANGER,
            ),
            btn("✏️ Watermark Text", callback_data="tier_cb:freemium:watermark", style=STYLE_PRIMARY),
        ])
    rows.append([
        btn("🔙 Back", callback_data="admin_cb:panel", style=STYLE_PRIMARY),
        btn("❌ Close", callback_data="admin_cb:close", style=STYLE_DANGER),
    ])
    return text, rows


def render_shortener_admin_panel(cfg: dict, notice: str = "") -> tuple[str, list[list[dict]]]:
    """Build Owner URL Shortener management text & colored inline buttons."""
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
        f"🔗 <b>URL Shortener &amp; Validity Panel</b>\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<blockquote>"
        f"📡 <b>Status:</b> {'🟢 ON' if enabled else '🔴 OFF'}\n"
        f"🌐 <b>Shortener API:</b> <code>{html.escape(api_url)}</code>\n"
        f"🔑 <b>API Key:</b> <code>{html.escape(masked)}</code>\n"
        f"⏳ <b>Access Validity:</b> <code>{format_hours_label(cur_hrs)}</code>"
        f"</blockquote>\n"
        f"{missing_hint}\n"
        f"<i>Niche buttons se shortener ON/OFF, site/API ya validity hours set karein:</i>"
    )

    toggle_lbl = "🔴 Turn OFF" if enabled else "🟢 Turn ON"
    toggle_style = STYLE_DANGER if enabled else STYLE_SUCCESS
    row1 = [
        btn(toggle_lbl, callback_data="shortener_cb:toggle", style=toggle_style),
        btn("🌐 Change Site / API", callback_data="shortener_cb:set_site", style=STYLE_PRIMARY),
    ]

    def _hr_btn(h: float) -> dict:
        selected = abs(cur_hrs - float(h)) < 0.01
        mark = "✅ " if selected else ""
        lbl = f"{mark}{int(h)}h" if float(h).is_integer() else f"{mark}{h}h"
        return btn(
            lbl,
            callback_data=f"shortener_cb:hrs:{h:g}",
            style=STYLE_SUCCESS if selected else STYLE_PRIMARY,
        )

    row2 = [_hr_btn(h) for h in HOUR_PRESETS[:4]]
    row3 = [_hr_btn(h) for h in HOUR_PRESETS[4:]] + [
        btn("✏️ Custom Hrs", callback_data="shortener_cb:hrs_custom", style=STYLE_PRIMARY)
    ]
    row4 = [
        btn("🔙 Back", callback_data="admin_cb:panel", style=STYLE_PRIMARY),
        btn("❌ Close", callback_data="shortener_cb:close", style=STYLE_DANGER),
    ]
    return text, [row1, row2, row3, row4]
