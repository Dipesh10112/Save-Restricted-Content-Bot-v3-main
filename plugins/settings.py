# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

from telethon import events, Button
import re
import os
import shutil
import string
import random
from shared_client import client as gf
from utils.func import get_bot_settings, get_user_data_key, save_user_data, users_collection
from utils.encrypt import ecs
from utils.shortener import is_valid_url

MESS = 'Customize settings for your files...'

active_conversations = {}


@gf.on(events.NewMessage(incoming=True, pattern=r'^/settings(?:@\w+)?$'))
async def settings_command(event):
    if not event.is_private:
        await event.respond('Please use /settings in a private chat.')
        return
    user_id = event.sender_id
    await send_settings_message(event.chat_id, user_id)


async def send_settings_message(chat_id, user_id):
    buttons = [
        [
            Button.inline('📝 Set Chat ID', b'setchat'),
            Button.inline('🏷️ Set Rename Tag', b'setrename')
        ],
        [
            Button.inline('📋 Set Caption', b'setcaption'),
            Button.inline('🔄 Replace Words', b'setreplacement')
        ],
        [
            Button.inline('🗑️ Remove Words', b'delete'),
            Button.inline('🔄 Reset Settings', b'reset')
        ],
        [
            Button.inline('🔑 Session Login', b'addsession'),
            Button.inline('🚪 Logout', b'logout')
        ],
        [
            Button.inline('🖼️ Set Thumbnail', b'setthumb'),
            Button.inline('❌ Remove Thumbnail', b'remthumb')
        ],
    ]
    settings = await get_bot_settings()
    report_url = settings.get("admin_contact") or settings.get("join_link") or ""
    if is_valid_url(report_url):
        buttons.append([Button.url('🆘 Report Errors', report_url)])
    await gf.send_message(chat_id, MESS, buttons=buttons)


@gf.on(events.CallbackQuery)
async def callback_query_handler(event):
    user_id = event.sender_id
    try:
        await event.answer()
    except Exception:
        pass

    callback_actions = {
        b'setchat': {
            'type': 'setchat',
            'message': (
                "Send me the ID of that chat (with -100 prefix):\n"
                "__👉 **Note:** if you are using a custom bot then your bot should be admin in that chat, otherwise this bot should be admin.__\n"
                "👉 __If you want to upload to a specific topic in a forum group, pass **-100CHANNELID/TOPIC_ID**, e.g. **-1004783898/12**__"
            )
        },
        b'setrename': {
            'type': 'setrename',
            'message': 'Send me the rename tag:'
        },
        b'setcaption': {
            'type': 'setcaption',
            'message': 'Send me the caption:'
        },
        b'setreplacement': {
            'type': 'setreplacement',
            'message': "Send me the replacement words in the format: 'WORD(s)' 'REPLACEWORD'"
        },
        b'addsession': {
            'type': 'addsession',
            'message': 'Send Pyrogram V2 session string:'
        },
        b'delete': {
            'type': 'deleteword',
            'message': 'Send words separated by space to delete them from caption/filename...'
        },
        b'setthumb': {
            'type': 'setthumb',
            'message': 'Please send the photo you want to set as the thumbnail.'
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
            await event.respond('Logged out and deleted session successfully.')
        else:
            await event.respond('You are not logged in.')
    elif event.data == b'reset':
        try:
            await users_collection.update_one(
                {'user_id': int(user_id)},
                {'$unset': {
                    'delete_words': '',
                    'replacement_words': '',
                    'rename_tag': '',
                    'caption': '',
                    'chat_id': ''
                }}
            )
            thumbnail_path = f'{user_id}.jpg'
            if os.path.exists(thumbnail_path):
                os.remove(thumbnail_path)
            await event.respond('✅ All settings reset successfully. To logout, click /logout')
        except Exception as e:
            await event.respond(f'Error resetting settings: {e}')
    elif event.data == b'remthumb':
        try:
            os.remove(f'{user_id}.jpg')
            await event.respond('Thumbnail removed successfully!')
        except FileNotFoundError:
            await event.respond('No thumbnail found to remove.')


async def start_conversation(event, user_id, conv_type, prompt_message):
    if user_id in active_conversations:
        await event.respond('Previous conversation cancelled. Starting new one.')

    msg = await event.respond(f'{prompt_message}\n\n(Send /cancel to cancel this operation)')
    active_conversations[user_id] = {'type': conv_type, 'message_id': msg.id}


@gf.on(events.NewMessage(pattern=r'^/cancel(?:@\w+)?$'))
async def cancel_conversation(event):
    if not event.is_private:
        return
    user_id = event.sender_id
    if user_id in active_conversations:
        await event.respond('Cancelled enjoy baby...')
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
            await event.respond('❌ Invalid chat ID format. Use `-1001234567890` or `-1001234567890/12`.')
            return
        await save_user_data(user_id, 'chat_id', chat_id)
        await event.respond('✅ Chat ID set successfully!')
    except Exception as e:
        await event.respond(f'❌ Error setting chat ID: {e}')


async def handle_setrename(event, user_id):
    rename_tag = (event.text or '').strip()
    await save_user_data(user_id, 'rename_tag', rename_tag)
    await event.respond(f'✅ Rename tag set to: {rename_tag}')


async def handle_setcaption(event, user_id):
    caption = event.text or ''
    await save_user_data(user_id, 'caption', caption)
    await event.respond('✅ Caption set successfully!')


async def handle_setreplacement(event, user_id):
    match = re.match(r"^'(.+?)' '(.+?)'$", (event.text or '').strip())
    if not match:
        await event.respond("❌ Invalid format. Usage: 'WORD(s)' 'REPLACEWORD'")
        return
    word, replace_word = match.groups()
    delete_words = await get_user_data_key(user_id, 'delete_words', [])
    if word in delete_words:
        await event.respond(f"❌ The word '{word}' is in the delete list and cannot be replaced.")
        return
    replacements = await get_user_data_key(user_id, 'replacement_words', {})
    replacements[word] = replace_word
    await save_user_data(user_id, 'replacement_words', replacements)
    await event.respond(f"✅ Replacement saved: '{word}' will be replaced with '{replace_word}'")


async def handle_addsession(event, user_id):
    session_string = (event.text or '').strip()
    if not session_string:
        await event.respond('❌ Empty session string. Operation cancelled.')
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
        await event.respond('✅ Session string encrypted and saved successfully!')
    except Exception as e:
        await event.respond(f'❌ Failed to save session string: {e}')


async def handle_deleteword(event, user_id):
    words_to_delete = (event.message.text or '').split()
    if not words_to_delete:
        await event.respond('❌ No words provided.')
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
    await event.respond(f"✅ Words added to delete list: {', '.join(words_to_delete)}")


async def handle_setthumb(event, user_id):
    if event.photo:
        temp_path = await event.download_media()
        if not temp_path or not os.path.exists(temp_path):
            await event.respond('❌ Failed to download thumbnail photo.')
            return
        try:
            thumb_path = f'{user_id}.jpg'
            if os.path.exists(thumb_path):
                os.remove(thumb_path)
            shutil.move(temp_path, thumb_path)
            await event.respond('✅ Thumbnail saved successfully!')
        except Exception as e:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            await event.respond(f'❌ Error saving thumbnail: {e}')
    else:
        await event.respond('❌ Please send a photo. Operation cancelled.')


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
        
