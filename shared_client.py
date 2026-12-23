# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

from telethon import TelegramClient
from config import API_ID, API_HASH, BOT_TOKEN
from pyrogram import Client

client = TelegramClient("telethonbot", API_ID, API_HASH)
app = Client("pyrogrambot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)


async def start_client():
    if not API_ID or not API_HASH or not BOT_TOKEN:
        raise ValueError("API_ID, API_HASH, and BOT_TOKEN must be set in environment variables.")
    if not client.is_connected():
        await client.start(bot_token=BOT_TOKEN)
        print("SpyLib started...", flush=True)
    if not app.is_connected:
        await app.start()
        print("Pyro App Started...", flush=True)
    return client, app


async def stop_clients():
    if getattr(app, "is_connected", False):
        try:
            await app.stop()
        except Exception as e:
            print(f"Error stopping app: {e}", flush=True)
    if client.is_connected():
        try:
            await client.disconnect()
        except Exception as e:
            print(f"Error disconnecting telethon client: {e}", flush=True)
    try:
        from utils.fast_transfer import close_all_fast_sessions
        await close_all_fast_sessions()
    except Exception as e:
        print(f"Error closing fast media sessions: {e}", flush=True)
    try:
        from utils.ui import close_ui_session
        await close_ui_session()
    except Exception as e:
        print(f"Error closing UI session: {e}", flush=True)
