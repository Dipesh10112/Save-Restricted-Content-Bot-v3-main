# Owner Admin Settings & URL Shortener Panel Plugin

import html
import os
import re
from pyrogram import filters
from pyrogram.enums import ChatType, ParseMode

from config import OWNER_ID
from shared_client import app
from utils.func import (
    LOGIN_TOPIC_TITLE,
    _format_user_topic_title,
    _parse_log_target,
    get_bot_settings,
    get_or_create_forum_topic,
    get_shortener_config,
    has_bot_access,
    send_log_event,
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
    render_force_sub_panel,
    render_log_group_panel,
    render_referral_panel,
    render_shortener_admin_panel,
    render_tier_panel,
)
from utils.ui import (
    STYLE_PRIMARY,
    btn,
    edit_styled_message,
    inspect_forum_chat_botapi,
    send_styled_message,
)

# {user_id: {"mode": str, "panel_msg": Message}}
_admin_input_state: dict[int, dict] = {}


def _is_waiting_for_admin_input(_, __, message):
    return bool(message.from_user and message.from_user.id in _admin_input_state)


admin_input_active = filters.create(_is_waiting_for_admin_input)

_ADMIN_FIELD_PROMPTS = {
    "join_link": (
        "📢 <b>Set Join Channel Link</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Apna channel link bhejein (e.g. <code>https://t.me/your_channel</code>).\n"
        "Button hatane ke liye <code>clear</code> bhejein.\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "admin_contact": (
        "💬 <b>Set Admin Contact Link</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Apna Telegram contact URL bhejein (e.g. <code>https://t.me/your_username</code>).\n"
        "Button hatane ke liye <code>clear</code> bhejein.\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "tutorial_video": (
        "📺 <b>Set How to Verify Tutorial Link</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Verification tutorial video/post URL bhejein (e.g. <code>https://t.me/your_channel/12</code>).\n"
        "Button hatane ke liye <code>clear</code> bhejein.\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "freemium_limit": (
        "📥 <b>Set Freemium Batch Limit</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "URL shortener se verify kiye gaye / free users ke liye max batch limit number bhejein "
        "(e.g. <code>10</code>, <code>50</code>; <code>0</code> = batch/single band).\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "premium_limit": (
        "💎 <b>Set Premium Batch Limit</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Owner aur <code>/add</code> se add kiye gaye Premium users ke liye max batch limit bhejein "
        "(e.g. <code>500</code>).\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "yt_cookies": (
        "🍪 <b>Set YouTube Cookies (Netscape Format)</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Apna <code>cookies.txt</code> file bhejein ya Netscape cookies text paste karein.\n"
        "Hatane ke liye <code>clear</code> bhejein.\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "insta_cookies": (
        "📸 <b>Set Instagram Cookies (Netscape Format)</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Apna Instagram <code>cookies.txt</code> file bhejein ya Netscape cookies text paste karein.\n"
        "Hatane ke liye <code>clear</code> bhejein.\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "force_sub_channel": (
        "🔒 <b>Set Force-Sub Channel ID / Username</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Channel ID (e.g. <code>-1001234567890</code>) ya username (<code>@your_channel</code>) bhejein.\n"
        "Clear karne ke liye <code>clear</code> bhejein.\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "referral_target": (
        "👥 <b>Set Referral Target Count</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Kitne naye invites par user ko free VIP reward mile? Number bhejein (<code>1–100</code>, e.g. <code>3</code>).\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "referral_reward_hours": (
        "⏳ <b>Set Referral Reward Hours</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Target poora hone par kitne ghante ka free access mile? (e.g. <code>12</code>, <code>24</code>, <code>48</code>).\n\n"
        "<i>Cancel karne ke liye /cancel bhejein.</i>"
    ),
    "log_group": (
        "🪵 <b>Set Owner Forum Log Group</b>\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "Apna Forum Supergroup ID bhejein (e.g. <code>-1001234567890</code>) jisme Topics ON ho aur Bot Admin ho.\n"
        "• Har user ke videos uske <b>Name • ID</b> topic mein backup honge\n"
        "• User logins alag <b>🔐 User Logins</b> topic mein jayenge\n"
        "Hatane ke liye <code>clear</code> bhejein.\n\n"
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
    uname = message.from_user.first_name or "Cutie"
    if ask_generate:
        prompt_text, prompt_rows = await build_generate_key_prompt(
            uid, user_name=uname, extra_notice=extra_notice
        )
    else:
        prompt_text, prompt_rows = await build_verification_prompt(
            client, uid, user_name=uname, extra_notice=extra_notice
        )
    await send_styled_message(
        message.chat.id,
        prompt_text,
        rows=prompt_rows,
        parse_mode="HTML",
        reply_to_message_id=message.id,
        pyro_message=message,
    )
    return False


@app.on_callback_query(filters.regex(r"^verify_gen_key$"))
async def handle_generate_key_callback(client, query):
    if not query.from_user or not query.message:
        return
    uid = query.from_user.id
    if await has_bot_access(uid):
        await query.answer("💋 Tum toh pehle se mere verified cutie ho! /start dabao~", show_alert=True)
        return
    cfg = await get_shortener_config()
    if not cfg.get("enabled"):
        await query.answer("✨ Shortener band hai jaan, seedha /start dabao~", show_alert=True)
        return

    await query.answer("✨ Bas 1 second jaan, tumhara special link bana rahi hoon~")
    try:
        await query.message.edit_text(
            "💫 <b>Bas ek pal ruko cutie~</b>\n<i>Tumhara secret verification link ready kar rahi hoon… 💋</i>",
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        pass

    uname = query.from_user.first_name or "Cutie"
    prompt_text, prompt_rows = await build_verification_prompt(client, uid, user_name=uname)
    res = await edit_styled_message(
        query.message.chat.id,
        query.message.id,
        prompt_text,
        rows=prompt_rows,
        parse_mode="HTML",
        pyro_message=query.message,
    )
    if res is None and not prompt_rows:
        await send_styled_message(
            query.message.chat.id,
            prompt_text,
            rows=prompt_rows,
            parse_mode="HTML",
            pyro_message=query.message,
        )


async def _show_admin_panel(target_msg, notice: str = "", edit: bool = False):
    settings = await get_bot_settings()
    shortener_cfg = await get_shortener_config()
    text, rows = render_admin_settings_panel(settings, shortener_cfg, notice=notice)
    if edit:
        await edit_styled_message(
            target_msg.chat.id,
            target_msg.id,
            text,
            rows=rows,
            parse_mode="HTML",
            pyro_message=target_msg,
        )
    else:
        await send_styled_message(
            target_msg.chat.id,
            text,
            rows=rows,
            parse_mode="HTML",
            reply_to_message_id=target_msg.id,
            pyro_message=target_msg,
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
        await query.answer("🚫 Naughty! Sirf Owner ke liye hai yeh~", show_alert=True)
        return
    if query.message and query.message.chat.type != ChatType.PRIVATE:
        await query.answer("Please use Admin Settings in private chat.", show_alert=True)
        return

    uid = query.from_user.id
    action = str(query.data or "").split(":", 1)[1]
    back_rows = [[btn("🔙 Back to Admin Settings", callback_data="admin_cb:panel", style=STYLE_PRIMARY)]]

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

    if action == "fsub_panel":
        _admin_input_state.pop(uid, None)
        await query.answer()
        text, rows = render_force_sub_panel(await get_bot_settings())
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "fsub_toggle":
        cur = await get_bot_settings()
        target = not bool(cur.get("force_sub_enabled"))
        if target and not cur.get("force_sub_channel"):
            await query.answer("⚠️ Pehle Channel ID / @username set karein!", show_alert=True)
            return
        updated = await update_bot_settings(force_sub_enabled=target)
        await query.answer(f"Force-Sub {'ON' if updated['force_sub_enabled'] else 'OFF'}")
        text, rows = render_force_sub_panel(updated)
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "fsub_channel":
        await query.answer()
        _admin_input_state[uid] = {"mode": "force_sub_channel", "panel_msg": query.message, "back_cb": "admin_cb:fsub_panel"}
        fsub_back = [[btn("🔙 Back to Force-Sub", callback_data="admin_cb:fsub_panel", style=STYLE_PRIMARY)]]
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            _ADMIN_FIELD_PROMPTS["force_sub_channel"],
            rows=fsub_back,
            parse_mode="HTML",
            pyro_message=query.message,
        )
        return

    if action == "log_panel":
        _admin_input_state.pop(uid, None)
        await query.answer()
        text, rows = render_log_group_panel(await get_bot_settings())
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "log_group":
        await query.answer()
        _admin_input_state[uid] = {"mode": "log_group", "panel_msg": query.message, "back_cb": "admin_cb:log_panel"}
        log_back = [[btn("🔙 Back to Log Group", callback_data="admin_cb:log_panel", style=STYLE_PRIMARY)]]
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            _ADMIN_FIELD_PROMPTS["log_group"],
            rows=log_back,
            parse_mode="HTML",
            pyro_message=query.message,
        )
        return

    if action in ("log_toggle_backup", "log_toggle_login"):
        cur = await get_bot_settings()
        field = "video_backup_enabled" if action == "log_toggle_backup" else "login_log_enabled"
        updated = await update_bot_settings(**{field: not bool(cur.get(field, True))})
        lbl = "Video Backup" if field == "video_backup_enabled" else "Login Topic"
        await query.answer(f"{lbl}: {'ON' if updated[field] else 'OFF'}")
        text, rows = render_log_group_panel(updated)
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "log_test":
        cur = await get_bot_settings()
        target = _parse_log_target(cur.get("log_group"))
        if target is None:
            await query.answer("⚠️ Pehle Log Group ID set karein!", show_alert=True)
            return
        await query.answer("🧪 Testing Forum Topics...")
        diag = await inspect_forum_chat_botapi(target)
        if diag.get("migrate_to_chat_id"):
            new_id = int(diag["migrate_to_chat_id"])
            cur = await update_bot_settings(log_group=str(new_id))
            target = new_id
            diag = await inspect_forum_chat_botapi(target)

        if not diag.get("ok"):
            note = (
                f"❌ <b>Group access nahi ho paaya:</b> <code>{html.escape(str(diag.get('error') or 'Unknown'))}</code>\n"
                f"<i>Check karein ki sahi <code>-100...</code> ID daala hai aur main bot group mein added hai.</i>"
            )
        elif diag.get("chat_type") == "channel":
            note = (
                "❌ <b>Yeh ek Channel hai!</b>\n"
                "Telegram mein Forum Topics sirf <b>Supergroup</b> mein bante hain — ek Group banake Topics ON karein aur uska ID daalein."
            )
        elif diag.get("chat_type") == "group":
            note = (
                "❌ <b>Yeh normal Group hai (Supergroup nahi)!</b>\n"
                "Group Settings → Edit → <b>Topics ON</b> karein. Topics ON hote hi Telegram naya <code>-100...</code> ID banata hai — wahi ID set karein."
            )
        elif not diag.get("is_forum"):
            note = (
                "❌ <b>Is Group mein Topics OFF hain!</b>\n"
                "Group Edit → <b>Topics</b> option ON karein, phir <b>Test Topics</b> dabaye."
            )
        elif diag.get("bot_status") not in ("administrator", "creator"):
            note = (
                "❌ <b>Main Bot group mein Admin nahi hai!</b>\n"
                "Bot ko Group Admin banayein aur <b>Manage Topics</b> permission ON karein."
            )
        elif not diag.get("can_manage_topics"):
            note = (
                "❌ <b>Manage Topics permission OFF hai!</b>\n"
                "Group Admins → Bot permissions → <b>Manage Topics</b> ON karein."
            )
        else:
            login_tid, l_err = await get_or_create_forum_topic(
                client, target, topic_key="login", title=LOGIN_TOPIC_TITLE
            )
            try:
                await send_log_event(
                    client,
                    "✅ <b>Log Group Verified!</b>\n"
                    "• <b>User Logins:</b> isi <code>🔐 User Logins</code> topic mein aayenge\n"
                    "• <b>User Backups:</b> jab koi user video/file extract karega tab uske <code>&lt;Name • UserID&gt;</code> topic mein auto-store hongi.",
                    topic_key="login",
                    topic_title=LOGIN_TOPIC_TITLE,
                    raise_on_error=True,
                )
                if l_err:
                    note = f"⚠️ <b>Topic issue:</b> <code>{html.escape(str(l_err)[:180])}</code>"
                else:
                    note = (
                        f"✅ <b>Log Group Ready ({html.escape(diag.get('title') or str(target))})!</b>\n"
                        f"🔐 Login Topic ID: <code>{login_tid}</code>\n"
                        f"<i>Users ke videos/files nikaalne par unke Name + User ID ka topic auto-ban jayega.</i>"
                    )
            except Exception as exc:
                note = f"❌ <b>Send Failed:</b> <code>{html.escape(str(exc)[:180])}</code>"
        text, rows = render_log_group_panel(cur, notice=note)
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "ref_panel":
        _admin_input_state.pop(uid, None)
        await query.answer()
        text, rows = render_referral_panel(await get_bot_settings())
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "ref_toggle":
        cur = await get_bot_settings()
        updated = await update_bot_settings(referral_enabled=not bool(cur.get("referral_enabled", True)))
        await query.answer(f"Referral {'ON' if updated['referral_enabled'] else 'OFF'}")
        text, rows = render_referral_panel(updated)
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action in ("ref_target", "ref_hours"):
        mode_key = "referral_target" if action == "ref_target" else "referral_reward_hours"
        await query.answer()
        _admin_input_state[uid] = {"mode": mode_key, "panel_msg": query.message, "back_cb": "admin_cb:ref_panel"}
        ref_back = [[btn("🔙 Back to Referral", callback_data="admin_cb:ref_panel", style=STYLE_PRIMARY)]]
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            _ADMIN_FIELD_PROMPTS[mode_key],
            rows=ref_back,
            parse_mode="HTML",
            pyro_message=query.message,
        )
        return

    if action in _ADMIN_FIELD_PROMPTS:
        await query.answer()
        _admin_input_state[uid] = {"mode": action, "panel_msg": query.message}
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            _ADMIN_FIELD_PROMPTS[action],
            rows=back_rows,
            parse_mode="HTML",
            pyro_message=query.message,
        )


async def _show_tier_panel(target_msg, tier: str, notice: str = ""):
    settings = await get_bot_settings()
    text, rows = render_tier_panel(settings, tier, notice=notice)
    await edit_styled_message(
        target_msg.chat.id,
        target_msg.id,
        text,
        rows=rows,
        parse_mode="HTML",
        pyro_message=target_msg,
    )


@app.on_callback_query(filters.regex(r"^tier_cb:(freemium|premium):"))
async def handle_tier_callback(client, query):
    if not query.from_user or query.from_user.id not in OWNER_ID:
        await query.answer("🚫 Naughty! Sirf Owner ke liye hai yeh~", show_alert=True)
        return
    if query.message and query.message.chat.type != ChatType.PRIVATE:
        await query.answer("Please use Admin Settings in private chat.", show_alert=True)
        return

    uid = query.from_user.id
    _, tier, action = str(query.data).split(":", 2)
    tier_name = "Premium" if tier == "premium" else "Freemium"
    back_rows = [[btn(f"🔙 Back to {tier_name} Controls", callback_data=f"tier_cb:{tier}:panel", style=STYLE_PRIMARY)]]

    if action == "panel":
        _admin_input_state.pop(uid, None)
        await query.answer()
        await _show_tier_panel(query.message, tier)
        return

    if action == "toggle_fast":
        cur = await get_bot_settings()
        new_val = not bool(cur.get(f"{tier}_fast", tier == "premium"))
        await update_bot_settings(**{f"{tier}_fast": new_val})
        await query.answer(f"{tier_name} Fast Speed: {'ON' if new_val else 'OFF'}")
        await _show_tier_panel(query.message, tier)
        return

    if action == "toggle_ytdl":
        cur = await get_bot_settings()
        new_val = not bool(cur.get(f"{tier}_ytdl", True))
        await update_bot_settings(**{f"{tier}_ytdl": new_val})
        await query.answer(f"{tier_name} /dl & /adl: {'ON' if new_val else 'OFF'}")
        await _show_tier_panel(query.message, tier)
        return

    if action == "toggle_wm" and tier == "freemium":
        cur = await get_bot_settings()
        new_val = not bool(cur.get("freemium_watermark_enabled", False))
        if new_val and not cur.get("freemium_watermark_text"):
            await query.answer("⚠️ Pehle Watermark Text set karein!", show_alert=True)
            return
        await update_bot_settings(freemium_watermark_enabled=new_val)
        await query.answer(f"Freemium Watermark: {'ON' if new_val else 'OFF'}")
        await _show_tier_panel(query.message, tier)
        return

    field_prompts = {
        "limit": (
            f"📥 <b>Set {tier_name} Batch Limit</b>\n"
            f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            f"Number bhejein (e.g. <code>{'500' if tier == 'premium' else '20'}</code>"
            f"{', <code>0</code> = batch band' if tier == 'freemium' else ''}).\n\n"
            f"<i>Cancel karne ke liye /cancel bhejein.</i>"
        ),
        "delay": (
            f"⏱ <b>Set {tier_name} Batch Delay (seconds)</b>\n"
            f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            f"Do messages ke beech kitne seconds ka wait ho? "
            f"(e.g. <code>0.5</code>, <code>2</code>, <code>10</code>; range <code>0–300</code>).\n\n"
            f"<i>Cancel karne ke liye /cancel bhejein.</i>"
        ),
        "workers": (
            f"🔀 <b>Set {tier_name} Parallel Workers</b>\n"
            f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            f"Parallel connections count bhejein (range <code>1–16</code>, recommended: <code>8</code> for Premium, <code>1–2</code> for Freemium).\n\n"
            f"<i>Cancel karne ke liye /cancel bhejein.</i>"
        ),
    }
    if tier == "freemium":
        field_prompts["watermark"] = (
            "💧 <b>Set Freemium Video Preview Watermark</b>\n"
            "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            "Koi bhi text bhejein jo sirf <b>Freemium users</b> ke video thumbnail preview par dikhega "
            "(max 64 chars, e.g. <code>@YourChannel</code> ya <code>FREE PREVIEW</code>).\n"
            "Hatane ke liye <code>clear</code> bhejein.\n\n"
            "<i>Cancel karne ke liye /cancel bhejein.</i>"
        )
    if action in field_prompts:
        await query.answer()
        _admin_input_state[uid] = {"mode": f"{tier}_{action}", "tier": tier, "panel_msg": query.message}
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            field_prompts[action],
            rows=back_rows,
            parse_mode="HTML",
            pyro_message=query.message,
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

    text, rows = render_shortener_admin_panel(cfg, notice=notice)
    await send_styled_message(
        message.chat.id,
        text,
        rows=rows,
        parse_mode="HTML",
        reply_to_message_id=message.id,
        pyro_message=message,
    )


@app.on_callback_query(filters.regex(r"^shortener_cb:"))
async def handle_shortener_callback(client, query):
    if not query.from_user or query.from_user.id not in OWNER_ID:
        await query.answer("🚫 Naughty! Sirf Owner ke liye hai yeh~", show_alert=True)
        return

    uid = query.from_user.id
    action = str(query.data or "").split(":", 1)[1]
    back_rows = [[btn("🔙 Back to Shortener Panel", callback_data="shortener_cb:panel", style=STYLE_PRIMARY)]]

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
        text, rows = render_shortener_admin_panel(cfg)
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            text,
            rows=rows,
            parse_mode="HTML",
            pyro_message=query.message,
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
        text, rows = render_shortener_admin_panel(cfg, notice=notice)
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            text,
            rows=rows,
            parse_mode="HTML",
            pyro_message=query.message,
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
        text, rows = render_shortener_admin_panel(cfg)
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            text,
            rows=rows,
            parse_mode="HTML",
            pyro_message=query.message,
        )
        return

    if action == "hrs_custom":
        await query.answer()
        _admin_input_state[uid] = {"mode": "hrs_custom", "panel_msg": query.message}
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            "⏱️ <b>Enter Custom Verification Hours</b>\n"
            "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            "Kitne ghante ke liye user ko access mile? Number bhejein "
            "(e.g. <code>0.5</code> for 30 mins, <code>3</code>, <code>8</code>, <code>72</code>):\n\n"
            "<i>Cancel karne ke liye /cancel bhejein.</i>",
            rows=back_rows,
            parse_mode="HTML",
            pyro_message=query.message,
        )
        return

    if action == "set_site":
        await query.answer()
        _admin_input_state[uid] = {"mode": "set_site", "panel_msg": query.message}
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            "🌐 <b>Change URL Shortener Website &amp; API Key</b>\n"
            "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            "Nayi shortener site inme se kisi bhi format mein bhejein:\n"
            "• <b>Full Sample API Link:</b>\n"
            "<code>https://gplinks.co/api?api=YOUR_API_KEY&amp;url=destination.com</code>\n"
            "• <b>Site + API Key:</b>\n"
            "<code>https://shrinkme.io/api | YOUR_API_KEY</code>\n"
            "• <b>Sirf Domain (purani key keep karne ke liye):</b>\n"
            "<code>newsite.in</code>\n\n"
            "<i>Cancel karne ke liye /cancel bhejein.</i>",
            rows=back_rows,
            parse_mode="HTML",
            pyro_message=query.message,
        )


@app.on_message(admin_input_active & (filters.text | filters.document) & filters.private, group=-1)
async def handle_admin_input(client, message):
    uid = message.from_user.id
    state = _admin_input_state.pop(uid, None)
    if not state:
        return
    raw_txt = (message.text or message.caption or "").strip()
    panel_msg = state.get("panel_msg")
    mode = state.get("mode")

    if mode in ("yt_cookies", "insta_cookies") and getattr(message, "document", None):
        doc_size = int(getattr(message.document, "file_size", 0) or 0)
        if doc_size > 1024 * 1024:
            try:
                await message.delete()
            except Exception:
                pass
            if panel_msg:
                back_rows = [[btn("🔙 Back to Admin Settings", callback_data="admin_cb:panel", style=STYLE_PRIMARY)]]
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>File too large!</b> 1 MB se chhoti <code>cookies.txt</code> bhejein.",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        tmp_cookie = await message.download()
        try:
            if tmp_cookie and os.path.exists(tmp_cookie):
                with open(tmp_cookie, "r", encoding="utf-8", errors="ignore") as cf:
                    raw_txt = cf.read().strip()
        finally:
            if tmp_cookie and os.path.exists(tmp_cookie):
                try:
                    os.remove(tmp_cookie)
                except Exception:
                    pass

    try:
        await message.delete()
    except Exception:
        pass

    is_shortener_mode = mode in ("hrs_custom", "set_site")
    tier_ctx = state.get("tier")
    if is_shortener_mode:
        back_cb = "shortener_cb:panel"
        back_lbl = "🔙 Back to Shortener Panel"
    elif tier_ctx in ("freemium", "premium"):
        back_cb = f"tier_cb:{tier_ctx}:panel"
        back_lbl = f"🔙 Back to {'Premium' if tier_ctx == 'premium' else 'Freemium'} Controls"
    elif state.get("back_cb") == "admin_cb:fsub_panel":
        back_cb = "admin_cb:fsub_panel"
        back_lbl = "🔙 Back to Force-Sub"
    elif state.get("back_cb") == "admin_cb:ref_panel":
        back_cb = "admin_cb:ref_panel"
        back_lbl = "🔙 Back to Referral"
    elif state.get("back_cb") == "admin_cb:log_panel":
        back_cb = "admin_cb:log_panel"
        back_lbl = "🔙 Back to Log Group"
    else:
        back_cb = "admin_cb:panel"
        back_lbl = "🔙 Back to Admin Settings"
    back_rows = [[btn(back_lbl, callback_data=back_cb, style=STYLE_PRIMARY)]]

    if raw_txt.lower().startswith("/cancel") or raw_txt.lower() == "cancel":
        if is_shortener_mode:
            cfg = await get_shortener_config()
            text, rows = render_shortener_admin_panel(cfg)
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg
                )
        elif tier_ctx in ("freemium", "premium") and panel_msg:
            await _show_tier_panel(panel_msg, tier_ctx)
        elif back_cb == "admin_cb:fsub_panel" and panel_msg:
            text, rows = render_force_sub_panel(await get_bot_settings())
            await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
        elif back_cb == "admin_cb:ref_panel" and panel_msg:
            text, rows = render_referral_panel(await get_bot_settings())
            await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
        elif back_cb == "admin_cb:log_panel" and panel_msg:
            text, rows = render_log_group_panel(await get_bot_settings())
            await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
        elif panel_msg:
            await _show_admin_panel(panel_msg, edit=True)
        return

    # --- Tier Watermark Text (Freemium-only) ---
    if mode == "freemium_watermark":
        if raw_txt.lower() in ("clear", "none", "off", "remove"):
            await update_bot_settings(freemium_watermark_enabled=False, freemium_watermark_text="")
            if panel_msg:
                await _show_tier_panel(
                    panel_msg, "freemium", notice="🗑 <b>Freemium preview watermark cleared &amp; turned OFF!</b>"
                )
            return
        clean_wm = " ".join(raw_txt.split())[:64]
        if not clean_wm:
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Koi valid text bhejein (max 64 chars)!</b>",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        await update_bot_settings(freemium_watermark_text=clean_wm, freemium_watermark_enabled=True)
        if panel_msg:
            await _show_tier_panel(
                panel_msg,
                "freemium",
                notice=f"✅ <b>Freemium Preview Watermark ON:</b> <code>{html.escape(clean_wm)}</code>",
            )
        return

    # --- Tier Numeric Controls (delay / workers / limit) ---
    if tier_ctx in ("freemium", "premium") and mode in (
        f"{tier_ctx}_delay", f"{tier_ctx}_workers", f"{tier_ctx}_limit"
    ):
        if mode.endswith("_delay"):
            try:
                val = float(raw_txt)
                if val < 0 or val > 300:
                    raise ValueError()
            except ValueError:
                if panel_msg:
                    await edit_styled_message(
                        panel_msg.chat.id,
                        panel_msg.id,
                        "❌ <b>Invalid delay!</b> <code>0</code> se <code>300</code> ke beech number bhejein.",
                        rows=back_rows,
                        parse_mode="HTML",
                        pyro_message=panel_msg,
                    )
                return
            await update_bot_settings(**{mode: val})
            if panel_msg:
                await _show_tier_panel(panel_msg, tier_ctx, notice=f"✅ <b>Delay updated to <code>{val:g}s</code>!</b>")
            return

        if mode.endswith("_workers"):
            if not raw_txt.isdigit() or not (1 <= int(raw_txt) <= 16):
                if panel_msg:
                    await edit_styled_message(
                        panel_msg.chat.id,
                        panel_msg.id,
                        "❌ <b>Invalid workers!</b> <code>1</code> se <code>16</code> ke beech integer bhejein.",
                        rows=back_rows,
                        parse_mode="HTML",
                        pyro_message=panel_msg,
                    )
                return
            val = int(raw_txt)
            await update_bot_settings(**{mode: val})
            if panel_msg:
                await _show_tier_panel(panel_msg, tier_ctx, notice=f"✅ <b>Workers updated to <code>{val}</code>!</b>")
            return

        if not raw_txt.isdigit():
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Invalid number!</b> Sirf integer bhejein.",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        val = int(raw_txt)
        if tier_ctx == "premium" and val < 1:
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Premium limit kam se kam 1 honi chahiye!</b>",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        await update_bot_settings(**{mode: val})
        if panel_msg:
            await _show_tier_panel(panel_msg, tier_ctx, notice=f"✅ <b>Batch Limit updated to <code>{val}</code>!</b>")
        return

    # --- Force-Sub, Referral & Log Group Admin Settings ---
    if mode in ("force_sub_channel", "log_group"):
        if raw_txt.lower() in ("clear", "none", "off", "remove"):
            extra = {"force_sub_enabled": False} if mode == "force_sub_channel" else {}
            updated = await update_bot_settings(**{mode: ""}, **extra)
            if panel_msg:
                if mode == "force_sub_channel":
                    text, rows = render_force_sub_panel(updated, notice="🗑 <b>Force-Sub channel cleared!</b>")
                    await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
                else:
                    text, rows = render_log_group_panel(updated, notice="🗑 <b>Log Group cleared!</b>")
                    await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
            return
        clean_ch = raw_txt.strip()
        priv_match = re.match(r"^(?:https?://)?(?:t\.me|telegram\.me)/c/(\d+)(?:/\d+)?(?:\?.*)?$", clean_ch)
        if priv_match:
            clean_ch = f"-100{priv_match.group(1)}"
        else:
            pub_match = re.match(r"^(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z0-9_]{4,})(?:/\d+)?(?:\?.*)?$", clean_ch)
            if pub_match:
                clean_ch = f"@{pub_match.group(1)}"
        if not re.match(r"^(?:-\d{6,}|@[A-Za-z0-9_]{4,})$", clean_ch):
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Invalid Channel/Group!</b> <code>-1001234567890</code> ya <code>@channel_username</code> bhejein.",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        updated = await update_bot_settings(**{mode: clean_ch})
        if panel_msg:
            if mode == "force_sub_channel":
                text, rows = render_force_sub_panel(updated, notice=f"✅ <b>Channel saved: <code>{html.escape(clean_ch)}</code></b>")
                await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
            else:
                diag = await inspect_forum_chat_botapi(_parse_log_target(clean_ch) or clean_ch)
                if diag.get("migrate_to_chat_id"):
                    clean_ch = str(diag["migrate_to_chat_id"])
                    updated = await update_bot_settings(log_group=clean_ch)
                    diag = await inspect_forum_chat_botapi(_parse_log_target(clean_ch) or clean_ch)
                warn = ""
                if diag.get("ok") and diag.get("chat_type") != "supergroup":
                    warn = f"\n⚠️ <b>Warning:</b> Yeh <code>{html.escape(diag.get('chat_type'))}</code> hai — Forum Topics sirf Supergroup mein bante hain!"
                elif diag.get("ok") and not diag.get("is_forum"):
                    warn = "\n⚠️ <b>Warning:</b> Group mein <b>Topics OFF</b> hain — Topics ON karein!"
                elif diag.get("ok") and not diag.get("can_manage_topics"):
                    warn = "\n⚠️ <b>Warning:</b> Bot ko Admin banake <b>Manage Topics</b> permission ON karein!"
                text, rows = render_log_group_panel(
                    updated, notice=f"✅ <b>Log Group saved: <code>{html.escape(clean_ch)}</code></b>{warn}"
                )
                await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
        return

    if mode == "referral_target":
        if not raw_txt.isdigit() or not (1 <= int(raw_txt) <= 100):
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Invalid count!</b> <code>1</code> se <code>100</code> ke beech integer bhejein.",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        updated = await update_bot_settings(referral_target=int(raw_txt))
        if panel_msg:
            text, rows = render_referral_panel(updated, notice=f"✅ <b>Target updated to <code>{updated['referral_target']}</code>!</b>")
            await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
        return

    if mode == "referral_reward_hours":
        try:
            hrs = float(raw_txt)
            if hrs < 0.5 or hrs > 720:
                raise ValueError()
        except ValueError:
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Invalid hours!</b> <code>0.5</code> se <code>720</code> ke beech number bhejein.",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        updated = await update_bot_settings(referral_reward_hours=hrs)
        if panel_msg:
            text, rows = render_referral_panel(
                updated, notice=f"✅ <b>Reward updated to <code>{format_hours_label(updated['referral_reward_hours'])}</code>!</b>"
            )
            await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
        return

    # --- Cookie Admin Settings ---
    if mode in ("yt_cookies", "insta_cookies"):
        if raw_txt.lower() in ("clear", "none", "off", "remove"):
            await update_bot_settings(**{mode: ""})
            if panel_msg:
                await _show_admin_panel(panel_msg, notice=f"🗑 <b>{mode} cleared!</b>", edit=True)
            return
        if not raw_txt or ("\t" not in raw_txt and not os.path.isfile(raw_txt)):
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Invalid Netscape cookies!</b> Browser extension se export ki hui <code>cookies.txt</code> paste/upload karein ya <code>clear</code> bhejein.",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        await update_bot_settings(**{mode: raw_txt})
        if panel_msg:
            await _show_admin_panel(panel_msg, notice=f"✅ <b>{mode} saved!</b>", edit=True)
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
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Invalid URL!</b> Valid link bhejein (e.g. <code>https://t.me/...</code>) ya <code>clear</code>.",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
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
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Invalid number!</b> Sirf positive integer bhejein (e.g. <code>0</code>, <code>50</code>, <code>500</code>).",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        val = int(raw_txt)
        if mode == "premium_limit" and val < 1:
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Premium limit kam se kam 1 honi chahiye!</b>",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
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
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Invalid number!</b> Positive hours bhejein (e.g. <code>4</code> ya <code>0.5</code>).",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        cfg = await update_shortener_config(expire_hours=hrs)
        text, rows = render_shortener_admin_panel(
            cfg, notice=f"✅ <b>Validity updated to {format_hours_label(cfg['expire_hours'])}!</b>"
        )
        if panel_msg:
            await edit_styled_message(
                panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg
            )
        return

    if mode == "set_site":
        new_url, new_key = parse_shortener_site_input(raw_txt)
        if not new_url:
            if panel_msg:
                await edit_styled_message(
                    panel_msg.chat.id,
                    panel_msg.id,
                    "❌ <b>Invalid website / API URL format!</b>\n<i>Valid domain ya full API link bhejein.</i>",
                    rows=back_rows,
                    parse_mode="HTML",
                    pyro_message=panel_msg,
                )
            return
        cfg = await update_shortener_config(api_url=new_url, api_key=new_key or None)
        text, rows = render_shortener_admin_panel(
            cfg, notice=f"✅ <b>Shortener updated to <code>{html.escape(new_url)}</code>!</b>"
        )
        if panel_msg:
            await edit_styled_message(
                panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg
            )
