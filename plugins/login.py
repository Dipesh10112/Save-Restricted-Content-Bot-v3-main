# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

import asyncio
import logging
import os
from pyrogram import Client, filters
from pyrogram.enums import ChatType
from pyrogram.errors import BadRequest, SessionPasswordNeeded, PhoneCodeInvalid, PhoneCodeExpired, MessageNotModified
from config import API_HASH, API_ID
from shared_client import app as bot
from utils.func import save_user_session, get_user_data, remove_user_session, save_user_bot, remove_user_bot
from utils.encrypt import ecs, dcs
from plugins.batch import UB, UC, IGNORED_COMMANDS
from utils.custom_filters import login_in_progress, set_user_step, get_user_step

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
model = "v3saver Team SPY"

STEP_PHONE = 1
STEP_CODE = 2
STEP_PASSWORD = 3
login_cache = {}


async def _safe_delete(message):
    try:
        await message.delete()
    except Exception as e:
        logger.warning(f'Could not delete message: {e}')


async def _stop_cached_uclient(user_id):
    client_obj = UC.pop(user_id, None)
    if client_obj is not None:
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
    old_cache = login_cache.pop(user_id, None)
    if old_cache and 'temp_client' in old_cache:
        try:
            await old_cache['temp_client'].disconnect()
        except Exception:
            pass
    set_user_step(user_id, STEP_PHONE)
    if delete_source:
        await _safe_delete(message)
    status_msg = await message.reply(
        "Please send your phone number with country code\n"
        "Example: `+12345678900`\n\n"
        "(Send /cancel to cancel)"
    )
    login_cache[user_id] = {'status_msg': status_msg}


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
        await callback_query.answer("Please use /login in private chat.", show_alert=True)
        return
    await callback_query.answer()
    await start_login_flow(callback_query.message, callback_query.from_user.id, delete_source=False)


@bot.on_message(filters.command("setbot") & filters.private)
async def set_bot_token(C, m):
    if not m.from_user:
        return
    user_id = m.from_user.id
    args = m.text.split(" ", 1)
    if len(args) < 2 or not args[1].strip():
        await m.reply_text("⚠️ Please provide a bot token. Usage: `/setbot token`", quote=True)
        return

    await _stop_cached_ubot(user_id)
    bot_token = args[1].strip()
    await save_user_bot(user_id, bot_token)
    await _safe_delete(m)
    await m.reply_text("✅ Bot token saved successfully.")


@bot.on_message(filters.command("rembot") & filters.private)
async def rem_bot_token(C, m):
    if not m.from_user:
        return
    user_id = m.from_user.id
    await _stop_cached_ubot(user_id)
    await remove_user_bot(user_id)
    await m.reply_text("✅ Bot token removed successfully.", quote=True)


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
        status_msg = await message.reply('Processing...')
        cache['status_msg'] = status_msg

    try:
        if step == STEP_PHONE:
            if not text.startswith('+'):
                await edit_message_safely(
                    status_msg,
                    '❌ Please provide a valid phone number starting with +'
                )
                return
            await edit_message_safely(status_msg, '🔄 Processing phone number...')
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
                    "✅ Verification code sent to your Telegram account.\n\n"
                    "Please enter the code you received like 1 2 3 4 5 (i.e. separated by space):"
                )
            except BadRequest as e:
                await edit_message_safely(
                    status_msg,
                    f"❌ Error: {str(e)}\nPlease try again with /login."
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
                await edit_message_safely(status_msg, '❌ Login session expired. Please run /login again.')
                login_cache.pop(user_id, None)
                set_user_step(user_id, None)
                return
            try:
                await edit_message_safely(status_msg, '🔄 Verifying code...')
                await temp_client.sign_in(phone, phone_code_hash, code)
                session_string = await temp_client.export_session_string()
                encrypted_session = ecs(session_string)
                await _stop_cached_uclient(user_id)
                await save_user_session(user_id, encrypted_session)
                await temp_client.disconnect()
                login_cache.pop(user_id, None)
                await edit_message_safely(status_msg, "✅ Logged in successfully!!")
                set_user_step(user_id, None)
            except SessionPasswordNeeded:
                set_user_step(user_id, STEP_PASSWORD)
                await edit_message_safely(
                    status_msg,
                    "🔒 Two-step verification is enabled.\nPlease enter your password:"
                )
            except (PhoneCodeInvalid, PhoneCodeExpired) as e:
                await edit_message_safely(
                    status_msg,
                    f'❌ {str(e)}. Please try again with /login.'
                )
                await temp_client.disconnect()
                login_cache.pop(user_id, None)
                set_user_step(user_id, None)

        elif step == STEP_PASSWORD:
            temp_client = cache.get('temp_client')
            if not temp_client:
                await edit_message_safely(status_msg, '❌ Login session expired. Please run /login again.')
                login_cache.pop(user_id, None)
                set_user_step(user_id, None)
                return
            try:
                await edit_message_safely(status_msg, '🔄 Verifying password...')
                await temp_client.check_password(text)
                session_string = await temp_client.export_session_string()
                encrypted_session = ecs(session_string)
                await _stop_cached_uclient(user_id)
                await save_user_session(user_id, encrypted_session)
                await temp_client.disconnect()
                login_cache.pop(user_id, None)
                await edit_message_safely(status_msg, "✅ Logged in successfully!!")
                set_user_step(user_id, None)
            except BadRequest as e:
                await edit_message_safely(
                    status_msg,
                    f"❌ Incorrect password: {str(e)}\nPlease try again:"
                )
    except Exception as e:
        logger.error(f'Error in login flow: {str(e)}')
        await edit_message_safely(
            status_msg,
            f"❌ An error occurred: {str(e)}\nPlease try again with /login."
        )
        temp_client = cache.get('temp_client')
        if temp_client:
            try:
                await temp_client.disconnect()
            except Exception:
                pass
        login_cache.pop(user_id, None)
        set_user_step(user_id, None)


async def edit_message_safely(message, text):
    """Helper function to edit message and handle errors"""
    try:
        await message.edit(text)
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
    if status_msg:
        await edit_message_safely(status_msg, '✅ Login process cancelled. Use /login to start again.')
    else:
        temp_msg = await message.reply('✅ Login process cancelled. Use /login to start again.')
        asyncio.create_task(_delete_later(temp_msg, 5))


@bot.on_message(filters.command('logout') & filters.private)
async def logout_command(client, message):
    if not message.from_user:
        return
    user_id = message.from_user.id
    await _safe_delete(message)
    status_msg = await message.reply('🔄 Processing logout request...')
    try:
        session_data = await get_user_data(user_id)
        if not session_data or 'session_string' not in session_data:
            await edit_message_safely(status_msg, '❌ No active session found for your account.')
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
                    '✅ Telegram session terminated successfully. Removing from database...'
                )
            except Exception as e:
                logger.error(f'Error terminating session: {str(e)}')
                await edit_message_safely(
                    status_msg,
                    f"⚠️ Error terminating Telegram session: {str(e)}\nStill removing from database..."
                )
            finally:
                try:
                    await temp_client.disconnect()
                except Exception:
                    pass
        except ValueError as e:
            logger.error(f'Error decrypting session during logout: {e}')

        await remove_user_session(user_id)
        await edit_message_safely(status_msg, '✅ Logged out successfully!!')
    except Exception as e:
        logger.error(f'Error in logout command: {str(e)}')
        try:
            await remove_user_session(user_id)
        except Exception:
            pass
        await _stop_cached_uclient(user_id)
        await edit_message_safely(status_msg, f'❌ An error occurred during logout: {str(e)}')

