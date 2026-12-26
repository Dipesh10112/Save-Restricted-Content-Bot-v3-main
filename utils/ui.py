# Styled Telegram Bot API UI helper (Bot API 9.4 colored InlineKeyboardButton support)
# Supports native button styles ("primary", "success", "danger") with clean fallback
# to Pyrogram or Telethon when needed.

import json
import asyncio
from typing import Any

import aiohttp
from pyrogram.enums import ParseMode
from pyrogram.errors import MessageNotModified
from pyrogram.types import InlineKeyboardButton as PyroIK, InlineKeyboardMarkup as PyroIKM
from telethon import Button as TelethonButton

from config import BOT_TOKEN

STYLE_PRIMARY = "primary"   # Blue
STYLE_SUCCESS = "success"   # Green
STYLE_DANGER = "danger"     # Red

_VALID_STYLES = {STYLE_PRIMARY, STYLE_SUCCESS, STYLE_DANGER}
_SESSION: aiohttp.ClientSession | None = None


def btn(
    text: str,
    *,
    callback_data: str | None = None,
    url: str | None = None,
    style: str | None = None,
) -> dict[str, Any]:
    """Create a library-agnostic inline button dict with optional Bot API color style."""
    spec: dict[str, Any] = {"text": str(text)}
    if callback_data is not None:
        spec["callback_data"] = str(callback_data)
    elif url is not None:
        spec["url"] = str(url)
    if style in _VALID_STYLES:
        spec["style"] = style
    return spec


def to_botapi_markup(rows: list[list[dict[str, Any]]] | None, *, include_style: bool = True) -> dict | None:
    if not rows:
        return None
    keyboard = []
    for row in rows:
        built_row = []
        for item in row:
            b: dict[str, Any] = {"text": item["text"]}
            if "callback_data" in item:
                b["callback_data"] = item["callback_data"]
            elif "url" in item:
                b["url"] = item["url"]
            if include_style and item.get("style") in _VALID_STYLES:
                b["style"] = item["style"]
            built_row.append(b)
        if built_row:
            keyboard.append(built_row)
    return {"inline_keyboard": keyboard} if keyboard else None


def to_pyrogram_markup(rows: list[list[dict[str, Any]]] | None) -> PyroIKM | None:
    if not rows:
        return None
    built = []
    for row in rows:
        built_row = []
        for item in row:
            if "callback_data" in item:
                built_row.append(PyroIK(item["text"], callback_data=item["callback_data"]))
            elif "url" in item:
                built_row.append(PyroIK(item["text"], url=item["url"]))
        if built_row:
            built.append(built_row)
    return PyroIKM(built) if built else None


def to_telethon_buttons(rows: list[list[dict[str, Any]]] | None) -> list | None:
    if not rows:
        return None
    built = []
    for row in rows:
        built_row = []
        for item in row:
            if "callback_data" in item:
                built_row.append(TelethonButton.inline(item["text"], item["callback_data"].encode("utf-8")))
            elif "url" in item:
                built_row.append(TelethonButton.url(item["text"], item["url"]))
        if built_row:
            built.append(built_row)
    return built if built else None


async def _get_session() -> aiohttp.ClientSession:
    global _SESSION
    if _SESSION is None or _SESSION.closed:
        timeout = aiohttp.ClientTimeout(total=25)
        _SESSION = aiohttp.ClientSession(timeout=timeout)
    return _SESSION


async def close_ui_session():
    global _SESSION
    if _SESSION is not None and not _SESSION.closed:
        try:
            await _SESSION.close()
        except Exception:
            pass
    _SESSION = None


async def _bot_api_call(
    method: str,
    payload: dict[str, Any] | None = None,
    form_data: aiohttp.FormData | None = None,
) -> tuple[bool, Any, str]:
    token = (BOT_TOKEN or "").strip()
    if not token:
        return False, None, "missing_bot_token"

    url = f"https://api.telegram.org/bot{token}/{method}"
    session = await _get_session()

    for attempt in range(2):
        try:
            if form_data is not None:
                async with session.post(url, data=form_data) as resp:
                    data = await resp.json(content_type=None)
            else:
                async with session.post(url, json=payload) as resp:
                    data = await resp.json(content_type=None)

            if isinstance(data, dict) and data.get("ok"):
                return True, data.get("result"), ""

            desc = str((data or {}).get("description") or "unknown_error")
            if "message is not modified" in desc.lower():
                return True, None, "not_modified"

            if attempt == 0 and isinstance(data, dict) and data.get("error_code") == 429:
                retry_after = float((data.get("parameters") or {}).get("retry_after") or 0)
                if 0 < retry_after <= 5 and form_data is None:
                    await asyncio.sleep(retry_after + 0.2)
                    continue

            return False, data, desc
        except Exception as e:
            if attempt == 0 and form_data is None:
                await asyncio.sleep(0.2)
                continue
            return False, None, str(e)

    return False, None, "unknown_error"


async def send_styled_message(
    chat_id: int | str,
    text: str,
    rows: list[list[dict[str, Any]]] | None = None,
    *,
    parse_mode: str = "HTML",
    reply_to_message_id: int | None = None,
    message_thread_id: int | None = None,
    disable_web_page_preview: bool = True,
    protect_content: bool = False,
    pyro_message=None,
    pyro_client=None,
    telethon_event=None,
    telethon_client=None,
):
    """Send a message via Bot API HTTP (supporting colored buttons), falling back to Pyrogram/Telethon."""
    payload: dict[str, Any] = {
        "chat_id": int(chat_id) if str(chat_id).lstrip("-").isdigit() else str(chat_id),
        "text": text,
    }
    if message_thread_id:
        payload["message_thread_id"] = int(message_thread_id)
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if disable_web_page_preview:
        payload["link_preview_options"] = {"is_disabled": True}
    if protect_content:
        payload["protect_content"] = True
    if reply_to_message_id:
        payload["reply_parameters"] = {
            "message_id": int(reply_to_message_id),
            "allow_sending_without_reply": True,
        }

    markup = to_botapi_markup(rows, include_style=True)
    if markup:
        payload["reply_markup"] = markup

    ok, result, desc = await _bot_api_call("sendMessage", payload=payload)
    if not ok and rows and any(k in desc.lower() for k in ("style", "keyboard", "button")):
        plain_markup = to_botapi_markup(rows, include_style=False)
        if plain_markup:
            payload["reply_markup"] = plain_markup
        ok, result, desc = await _bot_api_call("sendMessage", payload=payload)

    if ok:
        return result

    pyro_pm = ParseMode.HTML if str(parse_mode).upper() == "HTML" else None
    pyro_kb = to_pyrogram_markup(rows)
    if pyro_message is not None:
        return await pyro_message.reply_text(
            text,
            reply_markup=pyro_kb,
            parse_mode=pyro_pm,
            disable_web_page_preview=disable_web_page_preview,
            protect_content=protect_content,
        )
    if pyro_client is not None:
        return await pyro_client.send_message(
            chat_id,
            text,
            reply_markup=pyro_kb,
            parse_mode=pyro_pm,
            disable_web_page_preview=disable_web_page_preview,
            protect_content=protect_content,
        )

    tl_pm = "html" if str(parse_mode).upper() == "HTML" else None
    tl_kb = to_telethon_buttons(rows)
    if telethon_event is not None:
        return await telethon_event.reply(
            text,
            buttons=tl_kb,
            parse_mode=tl_pm,
            link_preview=not disable_web_page_preview,
        )
    if telethon_client is not None:
        return await telethon_client.send_message(
            chat_id,
            text,
            buttons=tl_kb,
            parse_mode=tl_pm,
            link_preview=not disable_web_page_preview,
        )
    return None


async def edit_styled_message(
    chat_id: int,
    message_id: int,
    text: str,
    rows: list[list[dict[str, Any]]] | None = None,
    *,
    parse_mode: str = "HTML",
    disable_web_page_preview: bool = True,
    pyro_message=None,
    telethon_event=None,
):
    """Edit a message via Bot API HTTP (supporting colored buttons), falling back to Pyrogram/Telethon."""
    payload: dict[str, Any] = {
        "chat_id": int(chat_id),
        "message_id": int(message_id),
        "text": text,
    }
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if disable_web_page_preview:
        payload["link_preview_options"] = {"is_disabled": True}

    markup = to_botapi_markup(rows, include_style=True)
    if markup:
        payload["reply_markup"] = markup

    ok, result, desc = await _bot_api_call("editMessageText", payload=payload)
    if not ok and rows and any(k in desc.lower() for k in ("style", "keyboard", "button")):
        plain_markup = to_botapi_markup(rows, include_style=False)
        if plain_markup:
            payload["reply_markup"] = plain_markup
        ok, result, desc = await _bot_api_call("editMessageText", payload=payload)

    if ok:
        return result

    if pyro_message is not None:
        pyro_pm = ParseMode.HTML if str(parse_mode).upper() == "HTML" else None
        try:
            return await pyro_message.edit_text(
                text,
                reply_markup=to_pyrogram_markup(rows),
                parse_mode=pyro_pm,
                disable_web_page_preview=disable_web_page_preview,
            )
        except MessageNotModified:
            return None
    if telethon_event is not None:
        tl_pm = "html" if str(parse_mode).upper() == "HTML" else None
        try:
            return await telethon_event.edit(
                text,
                buttons=to_telethon_buttons(rows),
                parse_mode=tl_pm,
                link_preview=not disable_web_page_preview,
            )
        except Exception:
            return None
    return None


async def send_styled_photo(
    chat_id: int,
    *,
    photo_file_id: str | None = None,
    photo_bytes: bytes | None = None,
    filename: str = "photo.jpg",
    caption: str = "",
    rows: list[list[dict[str, Any]]] | None = None,
    parse_mode: str = "HTML",
    reply_to_message_id: int | None = None,
) -> tuple[bool, str | None]:
    """Send a photo with Bot API colored inline buttons; returns (ok, botapi_file_id)."""
    markup = to_botapi_markup(rows, include_style=True)
    reply_params = (
        {"message_id": int(reply_to_message_id), "allow_sending_without_reply": True}
        if reply_to_message_id
        else None
    )

    if photo_file_id:
        payload: dict[str, Any] = {
            "chat_id": int(chat_id),
            "photo": photo_file_id,
            "caption": caption,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        if markup:
            payload["reply_markup"] = markup
        if reply_params:
            payload["reply_parameters"] = reply_params

        ok, result, desc = await _bot_api_call("sendPhoto", payload=payload)
        if not ok and rows and any(k in desc.lower() for k in ("style", "keyboard", "button")):
            plain = to_botapi_markup(rows, include_style=False)
            if plain:
                payload["reply_markup"] = plain
            ok, result, _ = await _bot_api_call("sendPhoto", payload=payload)

        if ok and isinstance(result, dict):
            photos = result.get("photo") or []
            fid = photos[-1].get("file_id") if photos else photo_file_id
            return True, fid
        if ok:
            return True, photo_file_id

    if photo_bytes:
        for use_style in (True, False):
            fd = aiohttp.FormData()
            fd.add_field("chat_id", str(int(chat_id)))
            if caption:
                fd.add_field("caption", caption)
            if parse_mode:
                fd.add_field("parse_mode", parse_mode)
            use_markup = to_botapi_markup(rows, include_style=use_style)
            if use_markup:
                fd.add_field("reply_markup", json.dumps(use_markup))
            if reply_params:
                fd.add_field("reply_parameters", json.dumps(reply_params))
            fd.add_field("photo", photo_bytes, filename=filename, content_type="image/jpeg")

            ok, result, desc = await _bot_api_call("sendPhoto", form_data=fd)
            if ok and isinstance(result, dict):
                photos = result.get("photo") or []
                fid = photos[-1].get("file_id") if photos else None
                return True, fid
            if ok:
                return True, None
            if not (any(k in desc.lower() for k in ("style", "keyboard", "button")) and use_style and rows):
                break

    return False, None


async def create_forum_topic_botapi_detailed(
    chat_id: int | str,
    title: str,
) -> tuple[int | None, str | None, int | None, bool]:
    """Create a Forum topic via Bot API HTTP.

    Returns (thread_id, err_desc, migrated_chat_id, telegram_responded).
    """
    clean_title = str(title or "Topic").strip()[:128] or "Topic"
    ok, result, desc = await _bot_api_call(
        "createForumTopic",
        payload={"chat_id": chat_id, "name": clean_title},
    )
    if ok and isinstance(result, dict) and result.get("message_thread_id"):
        return int(result["message_thread_id"]), None, None, True

    migrated = None
    responded = isinstance(result, dict) and ("ok" in result or "error_code" in result)
    if isinstance(result, dict):
        params = result.get("parameters")
        if isinstance(params, dict) and params.get("migrate_to_chat_id"):
            migrated = int(params["migrate_to_chat_id"])
    return None, (desc or "createForumTopic_failed"), migrated, responded


async def create_forum_topic_botapi(chat_id: int | str, title: str) -> tuple[int | None, str | None]:
    """Create a Forum topic via Telegram Bot API HTTP (immune to Pyrofork MTProto schema changes)."""
    tid, err, _migrated, _responded = await create_forum_topic_botapi_detailed(chat_id, title)
    return tid, err


async def inspect_forum_chat_botapi(chat_id: int | str) -> dict[str, Any]:
    """Inspect target chat type, forum status, and bot Manage Topics permission via Bot API HTTP."""
    info: dict[str, Any] = {
        "ok": False,
        "chat_id": chat_id,
        "chat_type": "",
        "title": "",
        "is_forum": False,
        "bot_status": "",
        "can_manage_topics": False,
        "migrate_to_chat_id": None,
        "error": "",
    }
    ok_chat, res_chat, desc_chat = await _bot_api_call("getChat", payload={"chat_id": chat_id})
    if not ok_chat or not isinstance(res_chat, dict):
        if isinstance(res_chat, dict):
            params = res_chat.get("parameters")
            if isinstance(params, dict) and params.get("migrate_to_chat_id"):
                info["migrate_to_chat_id"] = int(params["migrate_to_chat_id"])
        info["error"] = desc_chat or "getChat failed"
        return info

    info["ok"] = True
    info["chat_type"] = str(res_chat.get("type") or "").lower()
    info["title"] = str(res_chat.get("title") or res_chat.get("username") or "")
    info["is_forum"] = bool(res_chat.get("is_forum"))

    ok_me, res_me, _ = await _bot_api_call("getMe", payload={})
    bot_id = res_me.get("id") if (ok_me and isinstance(res_me, dict)) else None
    if bot_id:
        ok_mem, res_mem, desc_mem = await _bot_api_call(
            "getChatMember", payload={"chat_id": chat_id, "user_id": int(bot_id)}
        )
        if ok_mem and isinstance(res_mem, dict):
            info["bot_status"] = str(res_mem.get("status") or "").lower()
            if info["bot_status"] == "creator":
                info["can_manage_topics"] = True
            elif info["bot_status"] == "administrator":
                # Telegram defaults Manage Topics cleanly on forum supergroups if field is explicit or omitted
                info["can_manage_topics"] = bool(res_mem.get("can_manage_topics", True))
        else:
            info["error"] = desc_mem or ""
    return info
