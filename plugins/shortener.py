# Owner Admin Settings & URL Shortener Panel Plugin

import html
from pyrogram import filters
from pyrogram.enums import ChatType, ParseMode
from pyrogram.types import InlineKeyboardButton as KB, InlineKeyboardMarkup as KM

from config import OWNER_ID
from shared_client import app
from utils.func import (
    get_bot_settings,
    get_shortener_config,
    has_bot_access,
    update_bot_settings,
    update_shortener_config,
)
from utils.shortener import (
    build_generate_key_prompt,
    build_verification_prompt,
    format_hours_label,
    is_valid_url,
    parse_shortener_site_input,
    render_admin_settings_panel,
    render_shortener_admin_panel,
)

# {user_id: {"mode": str, "panel_msg": Message}}
_admin_input_state: dict[int, dict] = {}


def _is_waiting_for_admin_input(_, __, message):
    return bool(message.from_user and message.from_user.id in _admin_input_state)


admin_input_active = filters.create(_is_waiting_for_admin_input)

_ADMIN_FIELD_PROMPTS = {
    "join_link": (
        "📢 <b>Set Join Channel Link</b>\n\n"
        "Apna channel link bhejein (e.g. <code>https://t.me/your_channel</code>).\n"
        "Button hatane ke liye <code>clear</code> bhejein.\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "admin_contact": (
        "💬 <b>Set Admin Contact Link</b>\n\n"
        "Apna Telegram contact URL bhejein (e.g. <code>https://t.me/your_username</code>).\n"
        "Button hatane ke liye <code>clear</code> bhejein.\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "tutorial_video": (
        "📺 <b>Set How to Verify Tutorial Link</b>\n\n"
        "Verification tutorial video/post URL bhejein (e.g. <code>https://t.me/your_channel/12</code>).\n"
        "Button hatane ke liye <code>clear</code> bhejein.\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "freemium_limit": (
        "📥 <b>Set Freemium Batch Limit</b>\n\n"
        "URL shortener se verify kiye gaye / free users ke liye max batch limit number bhejein "
        "(e.g. <code>10</code>, <code>50</code>; <code>0</code> = batch/single band).\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "premium_limit": (
        "💎 <b>Set Premium Batch Limit</b>\n\n"
        "Owner aur <code>/add</code> se add kiye gaye Premium users ke liye max batch limit bhejein "
        "(e.g. <code>500</code>).\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
}


async def require_verified_or_prompt(client, message, extra_notice: str = "", ask_generate: bool = False) -> bool:
    """Return True if user is owner/premium OR shortener is OFF; else send verification prompt."""
    if not message.from_user:
        return False
    uid = message.from_user.id
    if await has_bot_access(uid):
        return True
    cfg = await get_shortener_config()
    if not cfg.get("enabled"):
        return True
    uname = message.from_user.first_name or "User"
    if ask_generate:
        prompt_text, prompt_kb = await build_generate_key_prompt(
            uid, user_name=uname, extra_notice=extra_notice
        )
    else:
        prompt_text, prompt_kb = await build_verification_prompt(
            client, uid, user_name=uname, extra_notice=extra_notice
        )
    await message.reply_text(
        prompt_text,
        reply_markup=prompt_kb,
        parse_mode=ParseMode.HTML,
        disable_web_page_preview=True,
    )
    return False


@app.on_callback_query(filters.regex(r"^verify_gen_key$"))
async def handle_generate_key_callback(client, query):
    if not query.from_user or not query.message:
        return
    uid = query.from_user.id
    if await has_bot_access(uid):
        await query.answer("✅ You are already verified! Send /start.", show_alert=True)
        return
    cfg = await get_shortener_config()
    if not cfg.get("enabled"):
        await query.answer("ℹ️ Shortener is disabled. Send /start.", show_alert=True)
        return

    await query.answer("Generating verification link...")
    try:
        await query.message.edit_text(
            "⏳ <b>Generating your verification link...</b>",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass

    uname = query.from_user.first_name or "User"
    prompt_text, prompt_kb = await build_verification_prompt(client, uid, user_name=uname)
    try:
        await query.message.edit_text(
            prompt_text,
            reply_markup=prompt_kb,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )
    except Exception:
        await query.message.reply_text(
            prompt_text,
            reply_markup=prompt_kb,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )


async def _show_admin_panel(target_msg, notice: str = "", edit: bool = False):
    settings = await get_bot_settings()
    shortener_cfg = await get_shortener_config()
    text, kb = render_admin_settings_panel(settings, shortener_cfg, notice=notice)
    if edit:
        await target_msg.edit_text(
            text, reply_markup=kb, parse_mode=ParseMode.HTML, disable_web_page_preview=True
        )
    else:
        await target_msg.reply_text(
            text, reply_markup=kb, parse_mode=ParseMode.HTML, disable_web_page_preview=True
        )


@app.on_message(filters.command(["admin", "adminsettings"]) & filters.private)
async def admin_settings_cmd(client, message):
    if not message.from_user or message.from_user.id not in OWNER_ID:
        return
    _admin_input_state.pop(message.from_user.id, None)
    await _show_admin_panel(message, edit=False)


@app.on_callback_query(filters.regex(r"^admin_cb:"))
async def handle_admin_callback(client, query):
    if not query.from_user or query.from_user.id not in OWNER_ID:
        await query.answer("🚫 Owner Only!", show_alert=True)
        return
    if query.message and query.message.chat.type != ChatType.PRIVATE:
        await query.answer("Please use Admin Settings in private chat.", show_alert=True)
        return

    uid = query.from_user.id
    action = str(query.data or "").split(":", 1)[1]
    back_kb = KM([[KB("🔙 Back to Admin Settings", callback_data="admin_cb:panel")]])

    if action == "close":
        _admin_input_state.pop(uid, None)
        await query.answer()
        try:
            await query.message.delete()
        except Exception:
            pass
        return

    if action == "open":
        _admin_input_state.pop(uid, None)
        await query.answer()
        await _show_admin_panel(query.message, edit=False)
        return

    if action == "panel":
        _admin_input_state.pop(uid, None)
        await query.answer()
        await _show_admin_panel(query.message, edit=True)
        return

    if action in _ADMIN_FIELD_PROMPTS:
        await query.answer()
        _admin_input_state[uid] = {"mode": action, "panel_msg": query.message}
        await query.message.edit_text(
            _ADMIN_FIELD_PROMPTS[action],
            reply_markup=back_kb,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )


@app.on_message(filters.command(["shortener", "verifyconfig"]) & filters.private)
async def shortener_config_cmd(client, message):
    if not message.from_user or message.from_user.id not in OWNER_ID:
        return

    raw = (message.text or "").strip()
    parts = raw.split(maxsplit=2)
    notice = ""

    if len(parts) >= 2:
        sub = parts[1].strip().lower()
        if sub in ("on", "enable", "true", "1"):
            cfg = await update_shortener_config(enabled=True)
            notice = (
                f"✅ <b>Shortener Enabled ({format_hours_label(cfg['expire_hours'])})</b>"
                if cfg["enabled"]
                else "⚠️ <b>Pehle Shortener URL aur API Key set karein!</b>"
            )
        elif sub in ("off", "disable", "false", "0"):
            cfg = await update_shortener_config(enabled=False)
            notice = "🚫 <b>Shortener Disabled!</b>"
        elif sub in ("hours", "hour", "time") and len(parts) >= 3:
            try:
                hrs = float(parts[2].strip())
                if hrs <= 0 or hrs > 8760:
                    raise ValueError()
                cfg = await update_shortener_config(expire_hours=hrs)
                notice = f"⏱️ <b>Validity updated to {format_hours_label(cfg['expire_hours'])}!</b>"
            except ValueError:
                await message.reply_text(
                    "❌ <b>Invalid hours.</b> Example: <code>/shortener hours 4</code>",
                    parse_mode=ParseMode.HTML,
                )
                return
        elif sub in ("set", "site", "url") and len(parts) >= 3:
            new_url, new_key = parse_shortener_site_input(parts[2])
            if not new_url:
                await message.reply_text(
                    "❌ <b>Invalid URL/API format.</b>", parse_mode=ParseMode.HTML
                )
                return
            cfg = await update_shortener_config(api_url=new_url, api_key=new_key or None)
            notice = f"✅ <b>Shortener updated to <code>{html.escape(new_url)}</code>!</b>"
        elif "." in parts[1]:
            rest = raw.split(maxsplit=1)[1]
            new_url, new_key = parse_shortener_site_input(rest)
            if new_url:
                cfg = await update_shortener_config(api_url=new_url, api_key=new_key or None)
                notice = f"✅ <b>Shortener updated to <code>{html.escape(new_url)}</code>!</b>"
            else:
                cfg = await get_shortener_config()
        else:
            cfg = await get_shortener_config()
    else:
        cfg = await get_shortener_config()

    text, kb = render_shortener_admin_panel(cfg, notice=notice)
    await message.reply_text(
        text, reply_markup=kb, parse_mode=ParseMode.HTML, disable_web_page_preview=True
    )


@app.on_callback_query(filters.regex(r"^shortener_cb:"))
async def handle_shortener_callback(client, query):
    if not query.from_user or query.from_user.id not in OWNER_ID:
        await query.answer("🚫 Owner Only!", show_alert=True)
        return

    uid = query.from_user.id
    action = str(query.data or "").split(":", 1)[1]
    back_kb = KM([[KB("🔙 Back to Shortener Panel", callback_data="shortener_cb:panel")]])

    if action == "close":
        _admin_input_state.pop(uid, None)
        await query.answer()
        try:
            await query.message.delete()
        except Exception:
            pass
        return

    if action == "panel":
        _admin_input_state.pop(uid, None)
        await query.answer()
        cfg = await get_shortener_config()
        text, kb = render_shortener_admin_panel(cfg)
        await query.message.edit_text(
            text, reply_markup=kb, parse_mode=ParseMode.HTML, disable_web_page_preview=True
        )
        return

    if action == "toggle":
        cur = await get_shortener_config()
        target = not cur.get("enabled")
        cfg = await update_shortener_config(enabled=target)
        if target and not cfg.get("enabled"):
            await query.answer("⚠️ Set Site/API first!", show_alert=True)
            notice = "⚠️ <b>Pehle Change Site / API se URL aur API Key set karein!</b>"
        else:
            await query.answer(f"Shortener {'ON' if cfg['enabled'] else 'OFF'}")
            notice = ""
        text, kb = render_shortener_admin_panel(cfg, notice=notice)
        await query.message.edit_text(
            text, reply_markup=kb, parse_mode=ParseMode.HTML, disable_web_page_preview=True
        )
        return

    if action.startswith("hrs:"):
        raw_h = action.split(":", 1)[1]
        try:
            hrs = float(raw_h)
            if hrs <= 0 or hrs > 8760:
                raise ValueError()
        except ValueError:
            await query.answer("❌ Invalid hours", show_alert=True)
            return
        cfg = await update_shortener_config(expire_hours=hrs)
        await query.answer(f"✅ Validity: {format_hours_label(cfg['expire_hours'])}")
        text, kb = render_shortener_admin_panel(cfg)
        await query.message.edit_text(
            text, reply_markup=kb, parse_mode=ParseMode.HTML, disable_web_page_preview=True
        )
        return

    if action == "hrs_custom":
        await query.answer()
        _admin_input_state[uid] = {"mode": "hrs_custom", "panel_msg": query.message}
        await query.message.edit_text(
            "⏱️ <b>Enter Custom Verification Hours</b>\n\n"
            "Kitne ghante ke liye user ko access mile? Number bhejein "
            "(e.g. <code>0.5</code> for 30 mins, <code>3</code>, <code>8</code>, <code>72</code>):\n\n"
            "<i>Cancel karne ke liye /cancel bhejein.</i>",
            reply_markup=back_kb,
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "set_site":
        await query.answer()
        _admin_input_state[uid] = {"mode": "set_site", "panel_msg": query.message}
        await query.message.edit_text(
            "🌐 <b>Change URL Shortener Website &amp; API Key</b>\n\n"
            "Nayi shortener site inme se kisi bhi format mein bhejein:\n"
            "• <b>Full Sample API Link:</b>\n"
            "<code>https://gplinks.co/api?api=YOUR_API_KEY&amp;url=destination.com</code>\n"
            "• <b>Site + API Key:</b>\n"
            "<code>https://shrinkme.io/api | YOUR_API_KEY</code>\n"
            "• <b>Sirf Domain (purani key keep karne ke liye):</b>\n"
            "<code>newsite.in</code>\n\n"
            "<i>Cancel karne ke liye /cancel bhejein.</i>",
            reply_markup=back_kb,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=True,
        )


@app.on_message(admin_input_active & filters.text & filters.private, group=-1)
async def handle_admin_input(client, message):
    uid = message.from_user.id
    state = _admin_input_state.pop(uid, None)
    if not state:
        return
    raw_txt = (message.text or "").strip()
    panel_msg = state.get("panel_msg")
    mode = state.get("mode")

    try:
        await message.delete()
    except Exception:
        pass

    is_shortener_mode = mode in ("hrs_custom", "set_site")
    back_cb = "shortener_cb:panel" if is_shortener_mode else "admin_cb:panel"
    back_lbl = "🔙 Back to Shortener Panel" if is_shortener_mode else "🔙 Back to Admin Settings"
    back_kb = KM([[KB(back_lbl, callback_data=back_cb)]])

    if raw_txt.lower().startswith("/cancel") or raw_txt.lower() == "cancel":
        if is_shortener_mode:
            cfg = await get_shortener_config()
            text, kb = render_shortener_admin_panel(cfg)
            if panel_msg:
                await panel_msg.edit_text(
                    text, reply_markup=kb, parse_mode=ParseMode.HTML, disable_web_page_preview=True
                )
        elif panel_msg:
            await _show_admin_panel(panel_msg, edit=True)
        return

    # --- URL-type Admin Settings ---
    if mode in ("join_link", "admin_contact", "tutorial_video"):
        if raw_txt.lower() in ("clear", "none", "off", "remove"):
            await update_bot_settings(**{mode: ""})
            if panel_msg:
                await _show_admin_panel(panel_msg, notice=f"🗑 <b>{mode} cleared!</b>", edit=True)
            return
        if not is_valid_url(raw_txt):
            if panel_msg:
                await panel_msg.edit_text(
                    "❌ <b>Invalid URL!</b> Valid link bhejein (e.g. <code>https://t.me/...</code>) ya <code>clear</code>.",
                    reply_markup=back_kb,
                    parse_mode=ParseMode.HTML,
                )
            return
        await update_bot_settings(**{mode: raw_txt})
        if panel_msg:
            await _show_admin_panel(panel_msg, notice=f"✅ <b>{mode} updated!</b>", edit=True)
        return

    # --- Integer Limit Admin Settings ---
    if mode in ("freemium_limit", "premium_limit"):
        if not raw_txt.isdigit():
            if panel_msg:
                await panel_msg.edit_text(
                    "❌ <b>Invalid number!</b> Sirf positive integer bhejein (e.g. <code>0</code>, <code>50</code>, <code>500</code>).",
                    reply_markup=back_kb,
                    parse_mode=ParseMode.HTML,
                )
            return
        val = int(raw_txt)
        if mode == "premium_limit" and val < 1:
            if panel_msg:
                await panel_msg.edit_text(
                    "❌ <b>Premium limit kam se kam 1 honi chahiye!</b>",
                    reply_markup=back_kb,
                    parse_mode=ParseMode.HTML,
                )
            return
        await update_bot_settings(**{mode: val})
        if panel_msg:
            await _show_admin_panel(
                panel_msg, notice=f"✅ <b>{mode} updated to <code>{val}</code>!</b>", edit=True
            )
        return

    # --- Shortener Panel Inputs ---
    if mode == "hrs_custom":
        try:
            hrs = float(raw_txt)
            if hrs <= 0 or hrs > 8760:
                raise ValueError()
        except ValueError:
            if panel_msg:
                await panel_msg.edit_text(
                    "❌ <b>Invalid number!</b> Positive hours bhejein (e.g. <code>4</code> ya <code>0.5</code>).",
                    reply_markup=back_kb,
                    parse_mode=ParseMode.HTML,
                )
            return
        cfg = await update_shortener_config(expire_hours=hrs)
        text, kb = render_shortener_admin_panel(
            cfg, notice=f"✅ <b>Validity updated to {format_hours_label(cfg['expire_hours'])}!</b>"
        )
        if panel_msg:
            await panel_msg.edit_text(
                text, reply_markup=kb, parse_mode=ParseMode.HTML, disable_web_page_preview=True
            )
        return

    if mode == "set_site":
        new_url, new_key = parse_shortener_site_input(raw_txt)
        if not new_url:
            if panel_msg:
                await panel_msg.edit_text(
                    "❌ <b>Invalid website / API URL format!</b>\n<i>Valid domain ya full API link bhejein.</i>",
                    reply_markup=back_kb,
                    parse_mode=ParseMode.HTML,
                )
            return
        cfg = await update_shortener_config(api_url=new_url, api_key=new_key or None)
        text, kb = render_shortener_admin_panel(
            cfg, notice=f"✅ <b>Shortener updated to <code>{html.escape(new_url)}</code>!</b>"
        )
        if panel_msg:
            await panel_msg.edit_text(
                text, reply_markup=kb, parse_mode=ParseMode.HTML, disable_web_page_preview=True
            )
