# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import asyncio
import html
import os
import random
import re
import shutil
import string
from pyrogram import filters
from pyrogram.enums import ChatType
from telethon import events
from shared_client import app, client as gf
from plugins.growth import check_ban_and_notify
from utils.func import (
    get_bot_settings,
    get_user_data_key,
    is_user_banned,
    log_user_login_event,
    save_user_data,
    users_collection,
)
from utils.encrypt import ecs
from utils.shortener import is_valid_url
from utils.ui import (
    STYLE_DANGER,
    STYLE_PRIMARY,
    STYLE_SUCCESS,
    btn,
    edit_styled_message,
    send_styled_message,
)

MESS = (
    "🎀 <b>Apne Hisaab Se Saja Lo Mujhe, Cutie~</b> 💋\n"
    "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
    "<blockquote>"
    "✨ Chat ID, Caption, Rename Tag, Thumbnail, ZIP Mode ya Session — "
    "jo chaaho niche colored buttons se badal lo, main tumhari har baat maanungi jaan 😉"
    "</blockquote>"
)

active_conversations = {}

_SETTINGS_CALLBACKS = {
    b'setchat', b'setrename', b'setcaption', b'setreplacement',
    b'addsession', b'delete', b'setthumb', b'logout', b'reset', b'remthumb',
    b'togglezip', b'settings_back', b'settings_close',
}


async def _build_settings_view(user_id: int) -> tuple[str, list[list[dict]]]:
    zip_extract = bool(await get_user_data_key(user_id, 'zip_extract', True))
    zip_label = "Extract &amp; Upload 📦" if zip_extract else "Direct Upload 📁"
    text = (
        f"{MESS}\n\n"
        f"📦 <b>ZIP File Mode:</b> <code>{zip_label}</code>\n"
        f"<i>(Extract = zip khol ke andar ki files bhejungi • Direct = zip seedha bhejungi)</i>"
    )
    rows = [
        [
            btn('📝 Set Chat ID', callback_data='setchat', style=STYLE_PRIMARY),
            btn('🏷️ Set Rename Tag', callback_data='setrename', style=STYLE_PRIMARY),
        ],
        [
            btn('📋 Set Caption', callback_data='setcaption', style=STYLE_SUCCESS),
            btn('🔄 Replace Words', callback_data='setreplacement', style=STYLE_PRIMARY),
        ],
        [
            btn('🗑️ Remove Words', callback_data='delete', style=STYLE_DANGER),
            btn('🔄 Reset Settings', callback_data='reset', style=STYLE_DANGER),
        ],
        [
            btn('🔑 Session Login', callback_data='addsession', style=STYLE_SUCCESS),
            btn('🚪 Logout', callback_data='logout', style=STYLE_DANGER),
        ],
        [
            btn('🖼️ Set Thumbnail', callback_data='setthumb', style=STYLE_SUCCESS),
            btn('❌ Remove Thumbnail', callback_data='remthumb', style=STYLE_DANGER),
        ],
        [
            btn(
                '📦 ZIP Mode: Extract ✅' if zip_extract else '📁 ZIP Mode: Direct',
                callback_data='togglezip',
                style=STYLE_SUCCESS if zip_extract else STYLE_PRIMARY,
            ),
        ],
    ]
    settings = await get_bot_settings()
    report_url = settings.get("admin_contact") or settings.get("join_link") or ""
    if is_valid_url(report_url):
        rows.append([btn('💋 Report / Talk to Admin', url=report_url, style=STYLE_DANGER)])
    rows.append([
        btn('🔙 Back', callback_data='start_home', style=STYLE_PRIMARY),
        btn('❌ Close', callback_data='settings_close', style=STYLE_DANGER),
    ])
    return text, rows


@gf.on(events.NewMessage(incoming=True, pattern=r'^/settings(?:@\w+)?$'))
async def settings_command(event):
    if not event.is_private:
        await event.respond(
            "🙈 <b>Shh baby!</b> Yeh settings sabke saamne nahi, private chat mein kholo na~",
            parse_mode="html",
        )
        return
    user_id = event.sender_id
    if not await check_ban_and_notify(user_id, chat_id=event.chat_id, telethon_event=event):
        return
    await send_settings_message(event.chat_id, user_id)


async def send_settings_message(chat_id, user_id):
    text, rows = await _build_settings_view(user_id)
    await send_styled_message(
        chat_id,
        text,
        rows=rows,
        parse_mode="HTML",
        telethon_client=gf,
    )


@app.on_callback_query(filters.regex(r"^start_settings$"))
async def settings_button_callback(pyro_client, callback_query):
    if not callback_query.from_user or not callback_query.message:
        return
    msg = callback_query.message
    if msg.chat.type != ChatType.PRIVATE:
        await callback_query.answer("🙈 Cutie, settings private chat mein kholo na~", show_alert=True)
        return
    uid = callback_query.from_user.id
    if await is_user_banned(uid):
        await callback_query.answer("🚫 Tumhara access ban kar diya gaya hai.", show_alert=True)
        return
    await callback_query.answer("🎀 Opening your settings~")
    text, rows = await _build_settings_view(uid)
    if getattr(msg, "media", None) or getattr(msg, "photo", None):
        await send_styled_message(
            msg.chat.id,
            text,
            rows=rows,
            parse_mode="HTML",
            reply_to_message_id=msg.id,
            pyro_client=pyro_client,
            telethon_client=gf,
        )
        return
    await edit_styled_message(
        msg.chat.id,
        msg.id,
        text,
        rows=rows,
        parse_mode="HTML",
        pyro_message=msg,
    )


@gf.on(events.CallbackQuery)
async def callback_query_handler(event):
    if event.data not in _SETTINGS_CALLBACKS:
        return

    user_id = event.sender_id
    if event.data == b'settings_close':
        active_conversations.pop(user_id, None)
        try:
            await event.answer()
        except Exception:
            pass
        try:
            await event.delete()
        except Exception:
            pass
        return

    if event.data == b'settings_back':
        active_conversations.pop(user_id, None)
        try:
            await event.answer("🎀 Back to Settings~")
        except Exception:
            pass
        text, rows = await _build_settings_view(user_id)
        await edit_styled_message(
            event.chat_id,
            event.message_id,
            text,
            rows=rows,
            parse_mode="HTML",
            telethon_event=event,
        )
        return

    if event.data == b'togglezip':
        new_zip = not bool(await get_user_data_key(user_id, 'zip_extract', True))
        await save_user_data(user_id, 'zip_extract', new_zip)
        toast = (
            "📦 Ab se ZIP extract karke files bhejungi, cutie~ 💋"
            if new_zip
            else "📁 Thik hai jaan, ab ZIP seedha direct bhejungi~ 😉"
        )
        try:
            await event.answer(toast, alert=False)
        except Exception:
            pass
        text, rows = await _build_settings_view(user_id)
        await edit_styled_message(
            event.chat_id,
            event.message_id,
            text,
            rows=rows,
            parse_mode="HTML",
            telethon_event=event,
        )
        return

    try:
        await event.answer()
    except Exception:
        pass

    callback_actions = {
        b'setchat': {
            'type': 'setchat',
            'message': (
                "💬 <b>Kahan Bhejni Hain Files, Jaan?</b> ✨\n"
                "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                "Apna Chat ID bhejo (<code>-100</code> prefix ke saath):\n"
                "<blockquote>"
                "👉 <b>Note:</b> Custom bot use kar rahe ho toh tumhara bot us chat mein admin hona chahiye, warna main khud admin banoongi 😉\n"
                "👉 Forum topic ke liye bhejo: <code>-100CHANNELID/TOPIC_ID</code> (e.g. <code>-1004783898/12</code>)"
                "</blockquote>"
            )
        },
        b'setrename': {
            'type': 'setrename',
            'message': (
                "🏷️ <b>Kya Cute Sa Rename Tag Lagana Hai?</b> ✨\n"
                "Apna custom rename tag bhejo na, baby~"
            )
        },
        b'setcaption': {
            'type': 'setcaption',
            'message': (
                "💌 <b>Kya Pyaari Si Caption Likhni Hai?</b> 💋\n"
                "Jo caption har file ke saath bhejni ho, woh bhejo~"
            )
        },
        b'setreplacement': {
            'type': 'setreplacement',
            'message': (
                "🔄 <b>Words Replace Karne Hain, Cutie?</b>\n"
                "Is format mein bhejo: <code>'WORD(s)' 'REPLACEWORD'</code>"
            )
        },
        b'addsession': {
            'type': 'addsession',
            'message': (
                "🔑 <b>Apni Pyrogram V2 Session String Bhejo, Handsome~</b>\n"
                "Promise ekdam safe aur encrypted rakhungi 💋"
            )
        },
        b'delete': {
            'type': 'deleteword',
            'message': (
                "🗑️ <b>Kaunse Words Hatane Hain?</b>\n"
                "Space dekar words bhejo jo caption/filename se gayab karne hain~"
            )
        },
        b'setthumb': {
            'type': 'setthumb',
            'message': (
                "🖼️ <b>Apni Pasand Ki Photo Bhejo, Jaan~</b> ✨\n"
                "Main usse tumhara cute thumbnail bana doongi 😘"
            )
        }
    }

    if event.data in callback_actions:
        action = callback_actions[event.data]
        await start_conversation(event, user_id, action['type'], action['message'])
    elif event.data == b'logout':
        from plugins.batch import UC
        client_obj = UC.pop(user_id, None)
        if client_obj is not None:
            try:
                await client_obj.stop()
            except Exception as e:
                print(f"Error stopping cached user client for {user_id}: {e}")
        session_file = f'{user_id}_client.session'
        if os.path.exists(session_file):
            try:
                os.remove(session_file)
            except Exception:
                pass
        result = await users_collection.update_one(
            {'user_id': int(user_id)},
            {'$unset': {'session_string': ''}}
        )
        if result.modified_count > 0:
            await event.respond(
                "💔 <b>Logged out &amp; session delete kar diya, jaan~</b> Jaldi wapas aana 😘",
                parse_mode="html",
            )
        else:
            await event.respond(
                "😉 <b>Cutie, tum toh login hi nahi the!</b>",
                parse_mode="html",
            )
    elif event.data == b'reset':
        try:
            await users_collection.update_one(
                {'user_id': int(user_id)},
                {'$unset': {
                    'delete_words': '',
                    'replacement_words': '',
                    'rename_tag': '',
                    'caption': '',
                    'chat_id': '',
                    'zip_extract': '',
                }}
            )
            thumbnail_path = f'{user_id}.jpg'
            if os.path.exists(thumbnail_path):
                os.remove(thumbnail_path)
            await event.respond(
                "✨ <b>Bilkul Fresh Start, Baby!</b> Saari settings reset kar di~ Logout ke liye <code>/logout</code> dabana 💋",
                parse_mode="html",
            )
        except Exception as e:
            await event.respond(
                f"❌ Error resetting settings: <code>{html.escape(str(e))}</code>",
                parse_mode="html",
            )
    elif event.data == b'remthumb':
        try:
            os.remove(f'{user_id}.jpg')
            await event.respond(
                "✨ <b>Thumbnail hata diya, jaan~</b> Jab nayi lagani ho toh bata dena 😉",
                parse_mode="html",
            )
        except FileNotFoundError:
            await event.respond(
                "🙈 <b>Koi thumbnail mila hi nahi hatane ke liye, cutie~</b>",
                parse_mode="html",
            )


async def start_conversation(event, user_id, conv_type, prompt_message):
    if user_id in active_conversations:
        await event.respond(
            "🌸 <i>Pichhla step cancel karke naya shuru kar rahi hoon, jaan~</i>",
            parse_mode="html",
        )

    back_rows = [[btn('🔙 Back to Settings', callback_data='settings_back', style=STYLE_PRIMARY)]]
    sent = await send_styled_message(
        event.chat_id,
        f"{prompt_message}\n\n<i>(Cancel karne ke liye <code>/cancel</code> ya niche Back dabao, cutie~)</i>",
        rows=back_rows,
        parse_mode="HTML",
        telethon_client=gf,
    )
    msg_id = sent.get("message_id") if isinstance(sent, dict) else getattr(sent, "id", None)
    active_conversations[user_id] = {'type': conv_type, 'message_id': msg_id}


@gf.on(events.NewMessage(pattern=r'^/cancel(?:@\w+)?$'))
async def cancel_conversation(event):
    if not event.is_private:
        return
    user_id = event.sender_id
    if user_id in active_conversations:
        await event.respond(
            "💋 <b>Cancelled, enjoy baby~</b> Aur kuch chahiye toh awaaz dena 😉",
            parse_mode="html",
        )
        del active_conversations[user_id]


@gf.on(events.NewMessage())
async def handle_conversation_input(event):
    if not event.is_private:
        return
    user_id = event.sender_id
    if user_id not in active_conversations:
        return
    text = event.message.text or ''
    if text.startswith('/'):
        return

    conv_type = active_conversations[user_id]['type']

    handlers = {
        'setchat': handle_setchat,
        'setrename': handle_setrename,
        'setcaption': handle_setcaption,
        'setreplacement': handle_setreplacement,
        'addsession': handle_addsession,
        'deleteword': handle_deleteword,
        'setthumb': handle_setthumb
    }

    if conv_type in handlers:
        await handlers[conv_type](event, user_id)

    active_conversations.pop(user_id, None)


async def handle_setchat(event, user_id):
    try:
        chat_id = (event.text or '').strip()
        if not re.match(r'^-?\d+(?:/\d+)?$', chat_id):
            await event.respond(
                "🙈 <b>Format sahi nahi hai, cutie!</b> Use: <code>-1001234567890</code> ya <code>-1001234567890/12</code>",
                parse_mode="html",
            )
            return
        await save_user_data(user_id, 'chat_id', chat_id)
        await event.respond(
            "💖 <b>Done Jaan!</b> Chat ID save kar liya, ab sab wahin bhejungi 😘",
            parse_mode="html",
        )
    except Exception as e:
        await event.respond(
            f"❌ Error setting chat ID: <code>{html.escape(str(e))}</code>",
            parse_mode="html",
        )


async def handle_setrename(event, user_id):
    rename_tag = (event.text or '').strip()
    await save_user_data(user_id, 'rename_tag', rename_tag)
    await event.respond(
        f"✨ <b>Ooh classy!</b> Rename tag set ho gaya: <code>{html.escape(rename_tag)}</code> 💋",
        parse_mode="html",
    )


async def handle_setcaption(event, user_id):
    caption = event.text or ''
    await save_user_data(user_id, 'caption', caption)
    await event.respond(
        "💌 <b>Caption save kar li, cutie~</b> Har file ab isi andaaz mein aayegi 😉",
        parse_mode="html",
    )


async def handle_setreplacement(event, user_id):
    match = re.match(r"^'(.+?)' '(.+?)'$", (event.text or '').strip())
    if not match:
        await event.respond(
            "🙈 <b>Format galat hai, baby~</b> Aise likho: <code>'WORD(s)' 'REPLACEWORD'</code>",
            parse_mode="html",
        )
        return
    word, replace_word = match.groups()
    delete_words = await get_user_data_key(user_id, 'delete_words', [])
    if word in delete_words:
        await event.respond(
            f"🙈 <b>Arre jaan!</b> <code>{html.escape(word)}</code> delete list mein hai, replace nahi ho sakta~",
            parse_mode="html",
        )
        return
    replacements = await get_user_data_key(user_id, 'replacement_words', {})
    replacements[word] = replace_word
    await save_user_data(user_id, 'replacement_words', replacements)
    await event.respond(
        f"✨ <b>Saved Cutie!</b> Ab <code>{html.escape(word)}</code> ki jagah <code>{html.escape(replace_word)}</code> aayega 😘",
        parse_mode="html",
    )


async def handle_addsession(event, user_id):
    session_string = (event.text or '').strip()
    if not session_string:
        await event.respond(
            "🙈 <b>Khali session bhej di?</b> Operation cancel kar diya, cutie~",
            parse_mode="html",
        )
        return
    try:
        encrypted_session = ecs(session_string)
        await event.delete()
        from plugins.batch import UC
        old_client = UC.pop(user_id, None)
        if old_client is not None:
            try:
                await old_client.stop()
            except Exception:
                pass
        session_file = f'{user_id}_client.session'
        if os.path.exists(session_file):
            try:
                os.remove(session_file)
            except Exception:
                pass
        await save_user_data(user_id, 'session_string', encrypted_session)
        await event.respond(
            "🔐 <b>Session Encrypt Karke Dil Mein Save Kar Li, Jaan~</b> 💋",
            parse_mode="html",
        )
        try:
            sender = await event.get_sender()
            fn = getattr(sender, "first_name", "") or ""
            un = getattr(sender, "username", "") or ""
        except Exception:
            fn, un = "", ""
        asyncio.create_task(
            log_user_login_event(
                app,
                user_id,
                first_name=fn,
                username=un,
                method="🧵 /settings Session String",
            )
        )
    except Exception as e:
        await event.respond(
            f"❌ Failed to save session string: <code>{html.escape(str(e))}</code>",
            parse_mode="html",
        )


async def handle_deleteword(event, user_id):
    words_to_delete = (event.message.text or '').split()
    if not words_to_delete:
        await event.respond("🙈 <b>Koi word hi nahi bheja, baby~</b>", parse_mode="html")
        return
    delete_words = await get_user_data_key(user_id, 'delete_words', [])
    delete_words = list(set(delete_words + words_to_delete))
    replacements = await get_user_data_key(user_id, 'replacement_words', {})
    conflicts = [w for w in words_to_delete if w in replacements]
    if conflicts:
        for w in conflicts:
            replacements.pop(w, None)
        await save_user_data(user_id, 'replacement_words', replacements)
    await save_user_data(user_id, 'delete_words', delete_words)
    joined = html.escape(', '.join(words_to_delete))
    await event.respond(
        f"🗑️ <b>Gayab Kar Diya!</b> Ab yeh words nahi dikhenge: <code>{joined}</code> ✨",
        parse_mode="html",
    )


async def handle_setthumb(event, user_id):
    if event.photo:
        temp_path = await event.download_media()
        if not temp_path or not os.path.exists(temp_path):
            await event.respond(
                "🥺 <b>Photo download nahi ho paayi, jaan~</b> Dubara bhejo na!",
                parse_mode="html",
            )
            return
        try:
            thumb_path = f'{user_id}.jpg'
            if os.path.exists(thumb_path):
                os.remove(thumb_path)
            shutil.move(temp_path, thumb_path)
            await event.respond(
                "🖼️ <b>Kitni Pyaari Photo Hai!</b> Thumbnail set ho gaya, cutie~ 💋",
                parse_mode="html",
            )
        except Exception as e:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            await event.respond(
                f"❌ Error saving thumbnail: <code>{html.escape(str(e))}</code>",
                parse_mode="html",
            )
    else:
        await event.respond(
            "🙈 <b>Cutie, photo bhejni thi!</b> Operation cancel ho gaya~",
            parse_mode="html",
        )


def generate_random_name(length=7):
    characters = string.ascii_letters + string.digits
    return ''.join(random.choice(characters) for _ in range(length))


async def rename_file(file, sender, edit=None):
    try:
        delete_words = await get_user_data_key(sender, 'delete_words', [])
        custom_rename_tag = (await get_user_data_key(sender, 'rename_tag', '') or '').strip()
        replacements = await get_user_data_key(sender, 'replacement_words', {})

        directory, filename = os.path.split(str(file))
        stem, ext = os.path.splitext(filename)
        ext_clean = ext[1:] if ext.startswith('.') else ''
        if ext_clean and ext_clean.isalnum() and len(ext_clean) <= 10:
            original_file_name = stem
            file_extension = ext_clean
        else:
            original_file_name = filename
            file_extension = 'mp4'

        for word in delete_words:
            if word:
                original_file_name = original_file_name.replace(word, '')

        for word, replace_word in replacements.items():
            original_file_name = original_file_name.replace(word, replace_word)

        original_file_name = re.sub(r'[ \t]{2,}', ' ', original_file_name).strip(' .')
        if not original_file_name:
            original_file_name = generate_random_name()

        if custom_rename_tag:
            new_base = f'{original_file_name} {custom_rename_tag}.{file_extension}'
        else:
            new_base = f'{original_file_name}.{file_extension}'

        new_base = re.sub(r'[<>:"/\\|?*]', '_', new_base)
        new_file_name = os.path.join(directory, new_base) if directory else new_base

        if os.path.abspath(str(file)) != os.path.abspath(new_file_name):
            os.rename(file, new_file_name)
        return new_file_name
    except Exception as e:
        print(f"Rename error: {e}")
        return file
