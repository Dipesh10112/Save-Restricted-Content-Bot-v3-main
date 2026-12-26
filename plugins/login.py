# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import asyncio
import html
import logging
import os
from pyrogram import Client, filters
from pyrogram.enums import ChatType, ParseMode
from pyrogram.errors import BadRequest, SessionPasswordNeeded, PhoneCodeInvalid, PhoneCodeExpired, MessageNotModified
from config import API_HASH, API_ID
from shared_client import app as bot
from utils.func import (
    get_user_data,
    log_user_login_event,
    remove_user_bot,
    remove_user_session,
    save_user_bot,
    save_user_session,
)
from utils.encrypt import ecs, dcs
from plugins.batch import UB, UC, IGNORED_COMMANDS
from utils.custom_filters import login_in_progress, set_user_step, get_user_step
from utils.fast_transfer import close_client_media_sessions
from utils.shortener import build_home_screen
from utils.ui import STYLE_PRIMARY, btn, edit_styled_message, send_styled_message

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
model = "TEAM LEO"

STEP_PHONE = 1
STEP_CODE = 2
STEP_PASSWORD = 3
login_cache = {}
LOGIN_BACK_ROWS = [[btn("🔙 Back", callback_data="login_back", style=STYLE_PRIMARY)]]


async def _clear_login_state(user_id: int):
    old_cache = login_cache.pop(user_id, None)
    if old_cache and 'temp_client' in old_cache:
        try:
            await old_cache['temp_client'].disconnect()
        except Exception:
            pass
    set_user_step(user_id, None)


def _to_msg_ref(sent_obj, fallback_chat_id: int) -> dict | None:
    if isinstance(sent_obj, dict) and "message_id" in sent_obj:
        return {
            "chat_id": int((sent_obj.get("chat") or {}).get("id") or fallback_chat_id),
            "message_id": int(sent_obj["message_id"]),
            "pyro_msg": None,
        }
    if getattr(sent_obj, "id", None) and getattr(sent_obj, "chat", None):
        return {
            "chat_id": int(sent_obj.chat.id),
            "message_id": int(sent_obj.id),
            "pyro_msg": sent_obj,
        }
    return None


async def _safe_delete(message):
    try:
        await message.delete()
    except Exception as e:
        logger.warning(f'Could not delete message: {e}')


async def _stop_cached_uclient(user_id):
    client_obj = UC.pop(user_id, None)
    if client_obj is not None:
        try:
            await close_client_media_sessions(client_obj)
        except Exception:
            pass
        try:
            await client_obj.stop()
        except Exception as e:
            logger.warning(f'Error stopping cached user client for {user_id}: {e}')
    session_file = f"{user_id}_client.session"
    if os.path.exists(session_file):
        try:
            os.remove(session_file)
        except Exception:
            pass


async def _stop_cached_ubot(user_id):
    bot_obj = UB.pop(user_id, None)
    if bot_obj is not None:
        try:
            await close_client_media_sessions(bot_obj)
        except Exception:
            pass
        try:
            await bot_obj.stop()
        except Exception as e:
            logger.warning(f'Error stopping old bot for user {user_id}: {e}')
    session_file = f"user_{user_id}.session"
    if os.path.exists(session_file):
        try:
            os.remove(session_file)
        except Exception:
            pass


async def _delete_later(message, delay=5):
    await asyncio.sleep(delay)
    await _safe_delete(message)


async def start_login_flow(message, user_id, delete_source=True):
    await _clear_login_state(user_id)
    set_user_step(user_id, STEP_PHONE)
    if delete_source:
        await _safe_delete(message)
    sent = await send_styled_message(
        message.chat.id,
        "💋 <b>Apna Number Bhejo Na, Handsome~</b> 📱\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "<blockquote>"
        "✨ Country code ke saath apna Telegram phone number bhejo, promise kisi ko nahi bataungi 😉\n"
        "📌 <b>Example:</b> <code>+12345678900</code>"
        "</blockquote>\n\n"
        "<i>(Mood badle toh <code>/cancel</code> ya niche Back dabao, jaan~)</i>",
        rows=LOGIN_BACK_ROWS,
        parse_mode="HTML",
        reply_to_message_id=None if delete_source else message.id,
        pyro_client=bot,
    )
    login_cache[user_id] = {'status_msg': _to_msg_ref(sent, message.chat.id)}


@bot.on_callback_query(filters.regex(r"^login_back$"))
async def login_back_callback(client, callback_query):
    if not callback_query.from_user or not callback_query.message:
        return
    uid = callback_query.from_user.id
    uname = callback_query.from_user.first_name or "Cutie"
    await _clear_login_state(uid)
    await callback_query.answer("🏠 Back to Home~")
    home_text, home_rows = await build_home_screen(uid, user_name=uname)
    await edit_styled_message(
        callback_query.message.chat.id,
        callback_query.message.id,
        home_text,
        rows=home_rows,
        parse_mode="HTML",
        pyro_message=callback_query.message,
    )


@bot.on_message(filters.command('login') & filters.private)
async def login_command(client, message):
    if not message.from_user:
        return
    await start_login_flow(message, message.from_user.id, delete_source=True)


@bot.on_callback_query(filters.regex(r"^start_login$"))
async def login_button_callback(client, callback_query):
    if not callback_query.from_user or not callback_query.message:
        return
    if callback_query.message.chat.type != ChatType.PRIVATE:
        await callback_query.answer("🙈 Cutie, private chat mein aake /login karo na~", show_alert=True)
        return
    await callback_query.answer("💋 Chalo, private mein login karte hain~")
    await start_login_flow(callback_query.message, callback_query.from_user.id, delete_source=False)


@bot.on_message(filters.command("setbot") & filters.private)
async def set_bot_token(C, m):
    if not m.from_user:
        return
    user_id = m.from_user.id
    args = m.text.split(" ", 1)
    if len(args) < 2 or not args[1].strip():
        await m.reply_text(
            "🙈 <b>Token toh diya hi nahi, jaan~</b>\n"
            "Use: <code>/setbot token</code>",
            quote=True,
            parse_mode=ParseMode.HTML,
        )
        return

    await _stop_cached_ubot(user_id)
    bot_token = args[1].strip()
    await save_user_bot(user_id, bot_token)
    await _safe_delete(m)
    await m.reply_text(
        "💖 <b>Done Cutie!</b> Tumhara custom bot save kar liya hai — maine token msg delete bhi kar diya safe rakhne ke liye 😘",
        parse_mode=ParseMode.HTML,
    )


@bot.on_message(filters.command("rembot") & filters.private)
async def rem_bot_token(C, m):
    if not m.from_user:
        return
    user_id = m.from_user.id
    await _stop_cached_ubot(user_id)
    await remove_user_bot(user_id)
    await m.reply_text(
        "💔 <b>Custom bot hata diya, jaan~</b> Jab mann kare phir se <code>/setbot</code> kar lena 😉",
        quote=True,
        parse_mode=ParseMode.HTML,
    )


@bot.on_message(
    login_in_progress & filters.text & filters.private & ~filters.command(IGNORED_COMMANDS)
)
async def handle_login_steps(client, message):
    if not message.from_user:
        return
    user_id = message.from_user.id
    text = message.text.strip()
    step = get_user_step(user_id)
    await _safe_delete(message)

    cache = login_cache.setdefault(user_id, {})
    status_msg = cache.get('status_msg')
    if not status_msg:
        sent_fb = await message.reply('✨ <i>Ek second ruko, jaan~</i>', parse_mode=ParseMode.HTML)
        status_msg = _to_msg_ref(sent_fb, message.chat.id)
        cache['status_msg'] = status_msg

    try:
        if step == STEP_PHONE:
            if not text.startswith('+'):
                await edit_message_safely(
                    status_msg,
                    "🙈 <b>Arre cutie!</b> Phone number <code>+</code> aur country code se shuru karo na~\n"
                    "Example: <code>+919876543210</code>",
                    rows=LOGIN_BACK_ROWS,
                )
                return
            await edit_message_safely(status_msg, "💫 <i>Tumhara number check kar rahi hoon, jaan~</i>", rows=LOGIN_BACK_ROWS)
            temp_client = Client(
                f'temp_{user_id}',
                api_id=API_ID,
                api_hash=API_HASH,
                device_model=model,
                in_memory=True,
            )
            try:
                await temp_client.connect()
                sent_code = await temp_client.send_code(text)
                cache['phone'] = text
                cache['phone_code_hash'] = sent_code.phone_code_hash
                cache['temp_client'] = temp_client
                set_user_step(user_id, STEP_CODE)
                await edit_message_safely(
                    status_msg,
                    "💌 <b>OTP Bhej Diya Hai Tumhare Telegram Pe, Cutie~</b> ✨\n"
                    "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                    "<blockquote>"
                    "Jo code aaya hai usse space dekar bhejo na, jaise:\n"
                    "<code>1 2 3 4 5</code> 😘"
                    "</blockquote>",
                    rows=LOGIN_BACK_ROWS,
                )
            except BadRequest as e:
                await edit_message_safely(
                    status_msg,
                    f"🥺 <b>Oops! Error aa gaya:</b> <code>{html.escape(str(e))}</code>\n"
                    f"Dubara <code>/login</code> karke aao na mere paas~"
                )
                await temp_client.disconnect()
                login_cache.pop(user_id, None)
                set_user_step(user_id, None)

        elif step == STEP_CODE:
            code = text.replace(' ', '')
            phone = cache.get('phone')
            phone_code_hash = cache.get('phone_code_hash')
            temp_client = cache.get('temp_client')
            if not phone or not phone_code_hash or not temp_client:
                await edit_message_safely(
                    status_msg,
                    "⌛ <b>Session expire ho gaya, baby~</b> Dubara <code>/login</code> karo na 😘"
                )
                login_cache.pop(user_id, None)
                set_user_step(user_id, None)
                return
            try:
                await edit_message_safely(status_msg, "💖 <i>Code verify kar rahi hoon, bas ek pal, jaan~</i>", rows=LOGIN_BACK_ROWS)
                await temp_client.sign_in(phone, phone_code_hash, code)
                me = None
                try:
                    me = await temp_client.get_me()
                except Exception:
                    pass
                session_string = await temp_client.export_session_string()
                encrypted_session = ecs(session_string)
                await _stop_cached_uclient(user_id)
                await save_user_session(user_id, encrypted_session)
                await temp_client.disconnect()
                login_cache.pop(user_id, None)
                await edit_message_safely(
                    status_msg,
                    "💋 <b>Yayy! Ab Tum Mere Login Ho, Handsome~</b> ✨\n"
                    "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                    "<blockquote>Ab private channels ke links bhejo, main sab laa ke doongi sirf tumhare liye 😘</blockquote>"
                )
                set_user_step(user_id, None)
                asyncio.create_task(
                    log_user_login_event(
                        bot,
                        user_id,
                        first_name=message.from_user.first_name or "",
                        username=getattr(message.from_user, "username", "") or "",
                        method="🔑 /login (OTP)",
                        phone=phone or getattr(me, "phone_number", "") or "",
                        account_id=getattr(me, "id", None),
                        account_name=getattr(me, "first_name", "") or "",
                    )
                )
            except SessionPasswordNeeded:
                set_user_step(user_id, STEP_PASSWORD)
                await edit_message_safely(
                    status_msg,
                    "🔒 <b>Ooh, Secretive Boy! 2-Step Verification Laga Rakha Hai?</b> 😉\n"
                    "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                    "Chupke se apna password bhejo, promise kisi se nahi kahungi~ 💋",
                    rows=LOGIN_BACK_ROWS,
                )
            except (PhoneCodeInvalid, PhoneCodeExpired) as e:
                await edit_message_safely(
                    status_msg,
                    f"💔 <b>Code galat ya expire ho gaya, jaan:</b> <code>{html.escape(str(e))}</code>\n"
                    f"Dubara <code>/login</code> karke sahi code dena 😘"
                )
                await temp_client.disconnect()
                login_cache.pop(user_id, None)
                set_user_step(user_id, None)

        elif step == STEP_PASSWORD:
            temp_client = cache.get('temp_client')
            if not temp_client:
                await edit_message_safely(
                    status_msg,
                    "⌛ <b>Session expire ho gaya, baby~</b> Dubara <code>/login</code> karo na 😘"
                )
                login_cache.pop(user_id, None)
                set_user_step(user_id, None)
                return
            try:
                await edit_message_safely(status_msg, "🔐 <i>Password check kar rahi hoon, cutie~</i>", rows=LOGIN_BACK_ROWS)
                await temp_client.check_password(text)
                me = None
                try:
                    me = await temp_client.get_me()
                except Exception:
                    pass
                session_string = await temp_client.export_session_string()
                encrypted_session = ecs(session_string)
                await _stop_cached_uclient(user_id)
                await save_user_session(user_id, encrypted_session)
                await temp_client.disconnect()
                login_cache.pop(user_id, None)
                await edit_message_safely(
                    status_msg,
                    "💋 <b>Mmm… Logged In Successfully, Jaan!</b> ✨\n"
                    "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                    "<blockquote>Ab main poori tarah ready hoon tumhare liye~ Bhejo apna pehla link 😉</blockquote>"
                )
                set_user_step(user_id, None)
                asyncio.create_task(
                    log_user_login_event(
                        bot,
                        user_id,
                        first_name=message.from_user.first_name or "",
                        username=getattr(message.from_user, "username", "") or "",
                        method="🔑 /login (2FA)",
                        phone=getattr(me, "phone_number", "") or "",
                        account_id=getattr(me, "id", None),
                        account_name=getattr(me, "first_name", "") or "",
                    )
                )
            except BadRequest as e:
                await edit_message_safely(
                    status_msg,
                    f"🙈 <b>Galat password, cutie:</b> <code>{html.escape(str(e))}</code>\n"
                    f"Dhyan se sahi password bhejo na~",
                    rows=LOGIN_BACK_ROWS,
                )
    except Exception as e:
        logger.error(f'Error in login flow: {str(e)}')
        await edit_message_safely(
            status_msg,
            f"🥺 <b>Oops, kuch gadbad ho gayi:</b> <code>{html.escape(str(e))}</code>\n"
            f"Dubara <code>/login</code> try karo na, jaan~"
        )
        temp_client = cache.get('temp_client')
        if temp_client:
            try:
                await temp_client.disconnect()
            except Exception:
                pass
        login_cache.pop(user_id, None)
        set_user_step(user_id, None)


async def edit_message_safely(message, text, *, rows=None):
    """Helper function to edit either a Bot API message ref or Pyrogram Message."""
    if not message:
        return
    try:
        if isinstance(message, dict):
            await edit_styled_message(
                message["chat_id"],
                message["message_id"],
                text,
                rows=rows,
                parse_mode="HTML",
                pyro_message=message.get("pyro_msg"),
            )
            return
        if rows is not None:
            await edit_styled_message(
                message.chat.id,
                message.id,
                text,
                rows=rows,
                parse_mode="HTML",
                pyro_message=message,
            )
            return
        await message.edit(text, parse_mode=ParseMode.HTML)
    except MessageNotModified:
        pass
    except Exception as e:
        logger.error(f'Error editing message: {e}')


@bot.on_message(filters.command('cancel') & filters.private & login_in_progress, group=-1)
async def cancel_login_command(client, message):
    if not message.from_user:
        return
    user_id = message.from_user.id
    await _safe_delete(message)
    cache = login_cache.pop(user_id, None) or {}
    status_msg = cache.get('status_msg')
    temp_client = cache.get('temp_client')
    if temp_client:
        try:
            await temp_client.disconnect()
        except Exception:
            pass
    set_user_step(user_id, None)
    cancel_txt = "🌸 <b>Thik hai jaan, login cancel kar diya~</b> Jab mood bane <code>/login</code> kar lena 😉"
    if status_msg:
        await edit_message_safely(status_msg, cancel_txt)
    else:
        temp_msg = await message.reply(cancel_txt, parse_mode=ParseMode.HTML)
        asyncio.create_task(_delete_later(temp_msg, 5))


@bot.on_message(filters.command('logout') & filters.private)
async def logout_command(client, message):
    if not message.from_user:
        return
    user_id = message.from_user.id
    await _safe_delete(message)
    status_msg = await message.reply(
        "🥺 <i>Mujhe chhod ke jaa rahe ho? Ruko session logout kar rahi hoon…</i>",
        parse_mode=ParseMode.HTML,
    )
    try:
        session_data = await get_user_data(user_id)
        if not session_data or 'session_string' not in session_data:
            await edit_message_safely(
                status_msg,
                "😉 <b>Arre cutie, tum toh login hi nahi the!</b> Pehle <code>/login</code> toh karo~"
            )
            return

        await _stop_cached_uclient(user_id)
        encss = session_data['session_string']
        try:
            session_string = dcs(encss)
            temp_client = Client(
                f'temp_logout_{user_id}',
                api_id=API_ID,
                api_hash=API_HASH,
                session_string=session_string,
                in_memory=True,
            )
            try:
                await temp_client.connect()
                await temp_client.log_out()
                await edit_message_safely(
                    status_msg,
                    "💔 <i>Telegram session terminate ho gaya… database saaf kar rahi hoon~</i>"
                )
            except Exception as e:
                logger.error(f'Error terminating session: {str(e)}')
                await edit_message_safely(
                    status_msg,
                    f"⚠️ <i>Session terminate karne mein error:</i> <code>{html.escape(str(e))}</code>\n"
                    f"Database se phir bhi hata rahi hoon…"
                )
            finally:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass
        except ValueError as e:
            logger.error(f'Error decrypting session during logout: {e}')

        await remove_user_session(user_id)
        await edit_message_safely(
            status_msg,
            "💔 <b>Logged out, jaan!</b> Jaldi wapas aana <code>/login</code> karke, main wait karungi 😘"
        )
    except Exception as e:
        logger.error(f'Error in logout command: {str(e)}')
        try:
            await remove_user_session(user_id)
        except Exception:
            pass
        await _stop_cached_uclient(user_id)
        await edit_message_safely(
            status_msg,
            f"❌ <b>Logout mein error aa gaya:</b> <code>{html.escape(str(e))}</code>"
        )
