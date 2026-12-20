# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

from telethon import TelegramClient
from config import API_ID, API_HASH, BOT_TOKEN, STRING
from pyrogram import Client
import sys

client = TelegramClient("telethonbot", API_ID, API_HASH)
app = Client("pyrogrambot", api_id=API_ID, api_hash=API_HASH, bot_token=BOT_TOKEN)
userbot = Client("4gbbot", api_id=API_ID, api_hash=API_HASH, session_string=STRING) if STRING else None


async def start_client():
    if not API_ID or not API_HASH or not BOT_TOKEN:
        raise ValueError("API_ID, API_HASH, and BOT_TOKEN must be set in environment variables.")
    if not client.is_connected():
        await client.start(bot_token=BOT_TOKEN)
        print("SpyLib started...", flush=True)
    if userbot is not None:
        try:
            await userbot.start()
            print("Userbot started...", flush=True)
        except Exception as e:
            print(f"Hey honey!! Check your premium string session, it may be invalid or expired: {e}", flush=True)
            sys.exit(1)
    if not app.is_connected:
        await app.start()
        print("Pyro App Started...", flush=True)
    return client, app, userbot


async def stop_clients():
    for name, c in (("userbot", userbot), ("app", app)):
        if c is not None and getattr(c, "is_connected", False):
            try:
                await c.stop()
            except Exception as e:
                print(f"Error stopping {name}: {e}")
    if client.is_connected():
        try:
            await client.disconnect()
        except Exception as e:
            print(f"Error disconnecting telethon client: {e}")

