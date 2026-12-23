# Owner Live Telegram UI Editor Plugin
# Allows live editing of Brand Name, Greeting, Home Body, Flirt Mode, Quotes,
# Home Banner/Photo Mode, and Home Button Labels + Colors without redeploying.

import html
import io
import os

from pyrogram import filters
from pyrogram.enums import ChatType

from config import OWNER_ID
from shared_client import app
from utils.func import (
    DEFAULT_UI_CONFIG,
    get_ui_config,
    reset_ui_config,
    start_photos_collection,
    update_ui_config,
)
from utils.shortener import build_home_screen
from utils.ui import (
    STYLE_DANGER,
    STYLE_PRIMARY,
    STYLE_SUCCESS,
    btn,
    edit_styled_message,
    send_styled_message,
    send_styled_photo,
    to_pyrogram_markup,
)

# {user_id: {"mode": str, "btn_key": str | None, "panel_msg": Message}}
_ui_editor_state: dict[int, dict] = {}


def _is_waiting_ui_input(_, __, message):
    return bool(message.from_user and message.from_user.id in _ui_editor_state)


ui_editor_active = filters.create(_is_waiting_ui_input)

_STYLE_LABELS = {
    "success": "🟢 Green",
    "primary": "🔵 Blue",
    "danger": "🔴 Red",
    None: "⚪ Default",
    "": "⚪ Default",
}
_PHOTO_MODE_LABELS = {
    "random": "🎲 Random Anime",
    "custom": "🖼️ Custom Banner",
    "off": "📝 Text Only (OFF)",
}
_BUTTON_NAMES = {
    "login": "🔑 Login Button",
    "help": "❓ Help Button",
    "settings": "🎀 Settings Button",
    "refer": "🎁 Refer Button",
    "channel": "📢 Channel Link Button",
    "admin_contact": "💋 Admin Contact Button",
}


def render_ui_editor_panel(ui_cfg: dict, notice: str = "") -> tuple[str, list[list[dict]]]:
    bot_name = ui_cfg.get("bot_name") or DEFAULT_UI_CONFIG["bot_name"]
    greeting = ui_cfg.get("home_greeting") or DEFAULT_UI_CONFIG["home_greeting"]
    body_preview = "Custom Text" if ui_cfg.get("home_body") else "Default Guide"
    flirt_on = bool(ui_cfg.get("flirt_mode", True))
    q_count = len(ui_cfg.get("flirt_quotes") or [])
    p_mode = _PHOTO_MODE_LABELS.get(ui_cfg.get("home_photo_mode", "random"), "🎲 Random Anime")

    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"🎨 <b>Live UI Editor Studio</b> ✨\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<i>Yahan se Home screen ka har text, photo, quote aur button color live badlo~ 😉</i>\n\n"
        f"<blockquote>"
        f"🏷️ <b>Brand Name:</b> <code>{html.escape(bot_name)}</code>\n"
        f"👋 <b>Greeting:</b> <code>{html.escape(greeting)}</code>\n"
        f"📝 <b>Home Body:</b> <code>{body_preview}</code>\n"
        f"💋 <b>Flirt Mode:</b> {'🟢 ON' if flirt_on else '🔴 OFF'}\n"
        f"💬 <b>Flirt Quotes:</b> <code>{q_count}</code> saved\n"
        f"🖼️ <b>Home Photo:</b> <code>{p_mode}</code>"
        f"</blockquote>\n\n"
        f"<i>Niche buttons se customize karein:</i>"
    )

    rows = [
        [
            btn("🏷️ Brand Name", callback_data="ui_ed:bot_name", style=STYLE_PRIMARY),
            btn("👋 Greeting", callback_data="ui_ed:home_greeting", style=STYLE_PRIMARY),
        ],
        [
            btn("📝 Home Body", callback_data="ui_ed:home_body", style=STYLE_PRIMARY),
            btn(
                f"💋 Flirt: {'ON' if flirt_on else 'OFF'}",
                callback_data="ui_ed:toggle_flirt",
                style=STYLE_SUCCESS if flirt_on else STYLE_DANGER,
            ),
        ],
        [
            btn(f"💬 Quotes ({q_count})", callback_data="ui_ed:quotes_panel", style=STYLE_PRIMARY),
            btn(f"🖼️ Photo: {ui_cfg.get('home_photo_mode', 'random').title()}", callback_data="ui_ed:cycle_photo", style=STYLE_PRIMARY),
        ],
        [
            btn("🖼 Upload Banner", callback_data="ui_ed:banner", style=STYLE_PRIMARY),
            btn("🎨 Edit Buttons", callback_data="ui_ed:btns_panel", style=STYLE_SUCCESS),
        ],
        [
            btn("👁️ Live Preview", callback_data="ui_ed:preview", style=STYLE_SUCCESS),
            btn("🔄 Reset All UI", callback_data="ui_ed:reset_all", style=STYLE_DANGER),
        ],
        [
            btn("🔙 Back", callback_data="admin_cb:panel", style=STYLE_PRIMARY),
            btn("❌ Close", callback_data="admin_cb:close", style=STYLE_DANGER),
        ],
    ]
    return text, rows


def render_quotes_panel(ui_cfg: dict, notice: str = "") -> tuple[str, list[list[dict]]]:
    quotes = ui_cfg.get("flirt_quotes") or []
    if quotes:
        lines = "\n".join(f"<b>{idx}.</b> <i>{html.escape(q[:70])}{'…' if len(q) > 70 else ''}</i>" for idx, q in enumerate(quotes[:12], 1))
        if len(quotes) > 12:
            lines += f"\n<i>…and {len(quotes) - 12} more</i>"
    else:
        lines = "<i>Koi quote save nahi hai.</i>"

    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"💬 <b>Flirty Quotes Manager</b> 💋\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<blockquote>{lines}</blockquote>\n\n"
        f"<i>Add/Remove karne ke liye niche dabao:</i>"
    )
    rows = [
        [
            btn("➕ Add Quote", callback_data="ui_ed:add_quote", style=STYLE_SUCCESS),
            btn("🗑 Remove Quote", callback_data="ui_ed:del_quote", style=STYLE_DANGER),
        ],
        [
            btn("🔄 Reset Default Quotes", callback_data="ui_ed:reset_quotes", style=STYLE_PRIMARY),
        ],
        [
            btn("🔙 Back", callback_data="ui_ed:panel", style=STYLE_PRIMARY),
            btn("❌ Close", callback_data="admin_cb:close", style=STYLE_DANGER),
        ],
    ]
    return text, rows


def render_buttons_panel(ui_cfg: dict, notice: str = "") -> tuple[str, list[list[dict]]]:
    btns = ui_cfg.get("buttons") or DEFAULT_UI_CONFIG["buttons"]
    lines = []
    for k, title in _BUTTON_NAMES.items():
        spec = btns.get(k) or DEFAULT_UI_CONFIG["buttons"][k]
        st_lbl = _STYLE_LABELS.get(spec.get("style"), "⚪ Default")
        lines.append(f"• <b>{title}:</b> <code>{html.escape(spec['text'])}</code> ({st_lbl})")

    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"🎨 <b>Home Buttons Label &amp; Color Editor</b>\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<blockquote>" + "\n".join(lines) + "</blockquote>\n\n"
        f"<i>Jis button ko edit karna ho use select karein:</i>"
    )

    keys = list(_BUTTON_NAMES.keys())
    rows = []
    for idx in range(0, len(keys), 2):
        pair = keys[idx : idx + 2]
        rows.append([
            btn(
                (btns.get(k) or DEFAULT_UI_CONFIG["buttons"][k])["text"],
                callback_data=f"ui_ed:btn:{k}",
                style=(btns.get(k) or DEFAULT_UI_CONFIG["buttons"][k]).get("style"),
            )
            for k in pair
        ])
    rows.append([
        btn("🔙 Back", callback_data="ui_ed:panel", style=STYLE_PRIMARY),
        btn("❌ Close", callback_data="admin_cb:close", style=STYLE_DANGER),
    ])
    return text, rows


def render_single_button_editor(ui_cfg: dict, btn_key: str, notice: str = "") -> tuple[str, list[list[dict]]]:
    btns = ui_cfg.get("buttons") or DEFAULT_UI_CONFIG["buttons"]
    spec = btns.get(btn_key) or DEFAULT_UI_CONFIG["buttons"][btn_key]
    cur_st = spec.get("style")
    st_lbl = _STYLE_LABELS.get(cur_st, "⚪ Default")
    title = _BUTTON_NAMES.get(btn_key, btn_key)

    prefix = f"{notice}\n\n" if notice else ""
    text = (
        f"{prefix}"
        f"✏️ <b>Editing {title}</b>\n"
        f"┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        f"<blockquote>"
        f"📝 <b>Current Label:</b> <code>{html.escape(spec['text'])}</code>\n"
        f"🎨 <b>Current Color:</b> {st_lbl}"
        f"</blockquote>\n\n"
        f"<i>Color change karne ke liye seedha niche tap karein:</i>"
    )
    rows = [
        [btn("✏️ Change Label Text", callback_data=f"ui_ed:btxt:{btn_key}", style=STYLE_PRIMARY)],
        [
            btn(f"{'✅ ' if cur_st == 'primary' else ''}🔵 Blue", callback_data=f"ui_ed:bcol:{btn_key}:primary", style=STYLE_PRIMARY),
            btn(f"{'✅ ' if cur_st == 'success' else ''}🟢 Green", callback_data=f"ui_ed:bcol:{btn_key}:success", style=STYLE_SUCCESS),
        ],
        [
            btn(f"{'✅ ' if cur_st == 'danger' else ''}🔴 Red", callback_data=f"ui_ed:bcol:{btn_key}:danger", style=STYLE_DANGER),
            btn(f"{'✅ ' if not cur_st else ''}⚪ Default", callback_data=f"ui_ed:bcol:{btn_key}:default"),
        ],
        [
            btn("🔄 Reset Button", callback_data=f"ui_ed:breset:{btn_key}", style=STYLE_DANGER),
            btn("🔙 Back", callback_data="ui_ed:btns_panel", style=STYLE_PRIMARY),
        ],
    ]
    return text, rows


async def _show_ui_panel(target_msg, notice: str = ""):
    ui_cfg = await get_ui_config()
    text, rows = render_ui_editor_panel(ui_cfg, notice=notice)
    await edit_styled_message(
        target_msg.chat.id, target_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=target_msg
    )


@app.on_callback_query(filters.regex(r"^ui_ed:"))
async def handle_ui_editor_callback(client, query):
    if not query.from_user or query.from_user.id not in OWNER_ID:
        await query.answer("🚫 Sirf Owner ke liye hai yeh~", show_alert=True)
        return
    if query.message and query.message.chat.type != ChatType.PRIVATE:
        await query.answer("Please use UI Editor in private chat.", show_alert=True)
        return

    uid = query.from_user.id
    action = str(query.data or "").split(":", 1)[1]
    back_main = [[btn("🔙 Back to UI Editor", callback_data="ui_ed:panel", style=STYLE_PRIMARY)]]

    if action == "panel":
        _ui_editor_state.pop(uid, None)
        await query.answer()
        await _show_ui_panel(query.message)
        return

    if action == "toggle_flirt":
        cur = await get_ui_config()
        updated = await update_ui_config(flirt_mode=not bool(cur.get("flirt_mode", True)))
        await query.answer(f"Flirt Mode: {'ON 💋' if updated['flirt_mode'] else 'OFF'}")
        text, rows = render_ui_editor_panel(updated)
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "cycle_photo":
        cur = await get_ui_config()
        order = ("random", "custom", "off")
        cur_mode = cur.get("home_photo_mode", "random")
        nxt = order[(order.index(cur_mode) + 1) % len(order)] if cur_mode in order else "random"
        if nxt == "custom" and not (cur.get("custom_banner_file_id") or cur.get("custom_banner_pyro_id")):
            # Check if custom banner exists in DB slot -1
            has_slot = await start_photos_collection.find_one({"slot": -1}, {"_id": 1})
            if not has_slot:
                nxt = "off"
        updated = await update_ui_config(home_photo_mode=nxt)
        await query.answer(f"Photo Mode: {_PHOTO_MODE_LABELS.get(nxt, nxt)}")
        text, rows = render_ui_editor_panel(updated)
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "reset_all":
        _ui_editor_state.pop(uid, None)
        updated = await reset_ui_config()
        await query.answer("🔄 UI reset to default!")
        text, rows = render_ui_editor_panel(updated, notice="🔄 <b>UI reset to default Velvet Rose theme!</b>")
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "preview":
        await query.answer("👁️ Sending Live Preview...")
        uname = query.from_user.first_name or "Boss"
        ui_cfg = await get_ui_config()
        home_text, home_rows = await build_home_screen(uid, user_name=uname, ui_cfg=ui_cfg)
        from plugins.premium import send_home_with_photo
        if await send_home_with_photo(
            query.message.chat.id,
            home_text,
            home_rows,
            ui_cfg=ui_cfg,
            pyro_message=query.message,
        ):
            return
        await send_styled_message(query.message.chat.id, home_text, rows=home_rows, parse_mode="HTML", pyro_client=client)
        return

    if action == "quotes_panel":
        _ui_editor_state.pop(uid, None)
        await query.answer()
        text, rows = render_quotes_panel(await get_ui_config())
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "reset_quotes":
        updated = await update_ui_config(flirt_quotes=list(DEFAULT_UI_CONFIG["flirt_quotes"]))
        await query.answer("🔄 Quotes reset!")
        text, rows = render_quotes_panel(updated, notice="🔄 <b>Default flirty quotes restored!</b>")
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action in ("add_quote", "del_quote"):
        await query.answer()
        _ui_editor_state[uid] = {"mode": action, "panel_msg": query.message, "back_cb": "ui_ed:quotes_panel"}
        q_back = [[btn("🔙 Back to Quotes", callback_data="ui_ed:quotes_panel", style=STYLE_PRIMARY)]]
        prompt = (
            "➕ <b>Add New Flirty Quote</b>\n┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\nNaya quote bhejein (max 240 chars):\n\n<i>Cancel: /cancel</i>"
            if action == "add_quote"
            else "🗑 <b>Remove Quote</b>\n┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\nJo quote hatana hai uska number bhejein (e.g. <code>2</code>):\n\n<i>Cancel: /cancel</i>"
        )
        await edit_styled_message(
            query.message.chat.id, query.message.id, prompt, rows=q_back, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action == "btns_panel":
        _ui_editor_state.pop(uid, None)
        await query.answer()
        text, rows = render_buttons_panel(await get_ui_config())
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action.startswith("btn:"):
        bkey = action.split(":", 1)[1]
        if bkey not in DEFAULT_UI_CONFIG["buttons"]:
            await query.answer("Unknown button", show_alert=True)
            return
        await query.answer()
        text, rows = render_single_button_editor(await get_ui_config(), bkey)
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action.startswith("bcol:"):
        _, bkey, col = action.split(":", 2)
        if bkey not in DEFAULT_UI_CONFIG["buttons"]:
            return
        cur = await get_ui_config()
        btns = dict(cur.get("buttons") or DEFAULT_UI_CONFIG["buttons"])
        cur_spec = dict(btns.get(bkey) or DEFAULT_UI_CONFIG["buttons"][bkey])
        cur_spec["style"] = None if col == "default" else col
        btns[bkey] = cur_spec
        updated = await update_ui_config(buttons=btns)
        await query.answer(f"Color updated: {_STYLE_LABELS.get(cur_spec['style'], col)}")
        text, rows = render_single_button_editor(updated, bkey)
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action.startswith("breset:"):
        bkey = action.split(":", 1)[1]
        if bkey not in DEFAULT_UI_CONFIG["buttons"]:
            return
        cur = await get_ui_config()
        btns = dict(cur.get("buttons") or DEFAULT_UI_CONFIG["buttons"])
        btns[bkey] = dict(DEFAULT_UI_CONFIG["buttons"][bkey])
        updated = await update_ui_config(buttons=btns)
        await query.answer("🔄 Button reset!")
        text, rows = render_single_button_editor(updated, bkey, notice="🔄 <b>Button reset to default!</b>")
        await edit_styled_message(
            query.message.chat.id, query.message.id, text, rows=rows, parse_mode="HTML", pyro_message=query.message
        )
        return

    if action.startswith("btxt:"):
        bkey = action.split(":", 1)[1]
        if bkey not in DEFAULT_UI_CONFIG["buttons"]:
            return
        await query.answer()
        _ui_editor_state[uid] = {
            "mode": "btxt",
            "btn_key": bkey,
            "panel_msg": query.message,
            "back_cb": f"ui_ed:btn:{bkey}",
        }
        b_back = [[btn("🔙 Back", callback_data=f"ui_ed:btn:{bkey}", style=STYLE_PRIMARY)]]
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            f"✏️ <b>Change Text for {_BUTTON_NAMES.get(bkey, bkey)}</b>\n┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\nNaya button label bhejein (emoji ke saath bhi chalega, max 48 chars):\n\n<i>Cancel: /cancel</i>",
            rows=b_back,
            parse_mode="HTML",
            pyro_message=query.message,
        )
        return

    field_prompts = {
        "bot_name": (
            "🏷️ <b>Set Brand Name</b>\n┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            "Naya bot title bhejein (e.g. <code>LEO EXTRACTOR 💋</code>) ya <code>reset</code>:\n\n<i>Cancel: /cancel</i>"
        ),
        "home_greeting": (
            "👋 <b>Set Home Greeting</b>\n┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            "Greeting line bhejein (user naam ke liye <code>{name}</code> use karein, e.g. <code>Hey {name} jaan~</code>) ya <code>reset</code>:\n\n<i>Cancel: /cancel</i>"
        ),
        "home_body": (
            "📝 <b>Set Custom Home Body Text</b>\n┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            "Quote box ke andar dikhane wala custom text bhejein (<code>{name}</code> supported) ya default guide ke liye <code>default</code>:\n\n<i>Cancel: /cancel</i>"
        ),
        "banner": (
            "🖼 <b>Upload Custom Home Banner Photo</b>\n┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            "Apni pasand ki photo bhejein (ya hatane ke liye <code>clear</code> bhejein):\n\n<i>Cancel: /cancel</i>"
        ),
    }
    if action in field_prompts:
        await query.answer()
        _ui_editor_state[uid] = {"mode": action, "panel_msg": query.message, "back_cb": "ui_ed:panel"}
        await edit_styled_message(
            query.message.chat.id,
            query.message.id,
            field_prompts[action],
            rows=back_main,
            parse_mode="HTML",
            pyro_message=query.message,
        )


@app.on_message(ui_editor_active & (filters.text | filters.photo) & filters.private, group=-1)
async def handle_ui_editor_input(client, message):
    uid = message.from_user.id
    state = _ui_editor_state.pop(uid, None)
    if not state:
        return

    mode = state.get("mode")
    panel_msg = state.get("panel_msg")
    back_cb = state.get("back_cb") or "ui_ed:panel"
    raw_txt = (message.text or message.caption or "").strip()

    if mode == "banner" and getattr(message, "photo", None):
        pyro_fid = message.photo.file_id
        dl_path = await message.download()
        img_bytes = b""
        try:
            if dl_path and os.path.exists(dl_path):
                with open(dl_path, "rb") as f:
                    img_bytes = f.read()
        finally:
            if dl_path and os.path.exists(dl_path):
                try:
                    os.remove(dl_path)
                except Exception:
                    pass
        try:
            await message.delete()
        except Exception:
            pass
        if img_bytes:
            await start_photos_collection.update_one(
                {"slot": -1},
                {"$set": {"slot": -1, "ext": "jpg", "image_bytes": img_bytes, "file_id": pyro_fid, "botapi_file_id": ""}},
                upsert=True,
            )
            await update_ui_config(
                home_photo_mode="custom",
                custom_banner_pyro_id=pyro_fid,
                custom_banner_file_id="",
            )
            if panel_msg:
                await _show_ui_panel(panel_msg, notice="🖼 <b>Custom Home Banner saved &amp; activated!</b>")
        return

    try:
        await message.delete()
    except Exception:
        pass

    if raw_txt.lower().startswith("/cancel") or raw_txt.lower() == "cancel":
        if panel_msg:
            if back_cb == "ui_ed:quotes_panel":
                text, rows = render_quotes_panel(await get_ui_config())
                await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
            elif back_cb.startswith("ui_ed:btn:"):
                bkey = back_cb.split(":", 2)[2]
                text, rows = render_single_button_editor(await get_ui_config(), bkey)
                await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
            else:
                await _show_ui_panel(panel_msg)
        return

    if mode == "banner":
        if raw_txt.lower() in ("clear", "none", "off", "remove"):
            await start_photos_collection.delete_one({"slot": -1})
            await update_ui_config(home_photo_mode="random", custom_banner_file_id="", custom_banner_pyro_id="")
            if panel_msg:
                await _show_ui_panel(panel_msg, notice="🗑 <b>Custom banner removed (back to Random Anime)!</b>")
            return
        if panel_msg:
            back_rows = [[btn("🔙 Back", callback_data="ui_ed:panel", style=STYLE_PRIMARY)]]
            await edit_styled_message(
                panel_msg.chat.id, panel_msg.id, "❌ <b>Please send a photo or type <code>clear</code>!</b>", rows=back_rows, parse_mode="HTML", pyro_message=panel_msg
            )
        return

    if mode == "bot_name":
        val = DEFAULT_UI_CONFIG["bot_name"] if raw_txt.lower() in ("reset", "default") else raw_txt
        await update_ui_config(bot_name=val)
        if panel_msg:
            await _show_ui_panel(panel_msg, notice="✅ <b>Brand Name updated!</b>")
        return

    if mode == "home_greeting":
        val = DEFAULT_UI_CONFIG["home_greeting"] if raw_txt.lower() in ("reset", "default") else raw_txt
        await update_ui_config(home_greeting=val)
        if panel_msg:
            await _show_ui_panel(panel_msg, notice="✅ <b>Home Greeting updated!</b>")
        return

    if mode == "home_body":
        val = "" if raw_txt.lower() in ("reset", "default", "clear") else raw_txt
        await update_ui_config(home_body=val)
        if panel_msg:
            await _show_ui_panel(panel_msg, notice="✅ <b>Home Body updated!</b>")
        return

    if mode == "add_quote":
        cur = await get_ui_config()
        quotes = list(cur.get("flirt_quotes") or [])
        if raw_txt:
            quotes.append(raw_txt[:240])
            await update_ui_config(flirt_quotes=quotes)
        if panel_msg:
            text, rows = render_quotes_panel(await get_ui_config(), notice="✅ <b>Quote added!</b>")
            await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
        return

    if mode == "del_quote":
        cur = await get_ui_config()
        quotes = list(cur.get("flirt_quotes") or [])
        if not raw_txt.isdigit() or not (1 <= int(raw_txt) <= len(quotes)):
            if panel_msg:
                q_back = [[btn("🔙 Back to Quotes", callback_data="ui_ed:quotes_panel", style=STYLE_PRIMARY)]]
                await edit_styled_message(
                    panel_msg.chat.id, panel_msg.id, f"❌ <b>Invalid index!</b> <code>1</code>–<code>{len(quotes)}</code> bhejein.", rows=q_back, parse_mode="HTML", pyro_message=panel_msg
                )
            return
        quotes.pop(int(raw_txt) - 1)
        await update_ui_config(flirt_quotes=quotes)
        if panel_msg:
            text, rows = render_quotes_panel(await get_ui_config(), notice="🗑 <b>Quote removed!</b>")
            await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
        return

    if mode == "btxt":
        bkey = state.get("btn_key")
        if not bkey or bkey not in DEFAULT_UI_CONFIG["buttons"]:
            return
        cur = await get_ui_config()
        btns = dict(cur.get("buttons") or DEFAULT_UI_CONFIG["buttons"])
        spec = dict(btns.get(bkey) or DEFAULT_UI_CONFIG["buttons"][bkey])
        spec["text"] = DEFAULT_UI_CONFIG["buttons"][bkey]["text"] if raw_txt.lower() in ("reset", "default") else raw_txt[:48]
        btns[bkey] = spec
        updated = await update_ui_config(buttons=btns)
        if panel_msg:
            text, rows = render_single_button_editor(updated, bkey, notice="✅ <b>Label updated!</b>")
            await edit_styled_message(panel_msg.chat.id, panel_msg.id, text, rows=rows, parse_mode="HTML", pyro_message=panel_msg)
