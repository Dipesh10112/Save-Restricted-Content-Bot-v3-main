# Copyright (c) 2025 devgagan : https://github.com/devgaganin.
# Licensed under the GNU General Public License v3.0.
# See LICENSE file in the repository root for full license text.

import html
import logging
from telethon import events
from shared_client import app, client as bot_client
from utils.func import (
    get_bot_settings,
    get_premium_details,
    is_private_chat,
    get_display_name,
    get_user_data,
    has_bot_access,
    invalidate_premium_cache,
    send_log_event,
    users_collection,
    premium_users_collection,
    utc_now,
    format_ist,
)
from config import OWNER_ID

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO,
)
logger = logging.getLogger('leo_extractor')


@bot_client.on(events.NewMessage(pattern=r'^/stats(?:@\w+)?$'))
async def stats_handler(event):
    if not await is_private_chat(event):
        return
    if event.sender_id not in OWNER_ID:
        return
    try:
        from plugins.batch import ACTIVE_USERS
        now = utc_now()
        total_users = await users_collection.count_documents({})
        logged_in = await users_collection.count_documents({"session_string": {"$exists": True, "$ne": ""}})
        custom_bots = await users_collection.count_documents({"bot_token": {"$exists": True, "$ne": ""}})
        active_premium = await premium_users_collection.count_documents({
            "subscription_end": {"$gt": now},
            "verified_via": {"$ne": "shortener"},
        })
        active_freemium = await premium_users_collection.count_documents({
            "subscription_end": {"$gt": now},
            "verified_via": "shortener",
        })
        active_batches = len(ACTIVE_USERS)
        await event.respond(
            "📊 <b>Bot Ki Dhadkan — Live Stats</b> ✨\n"
            "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
            "<blockquote>"
            f"👥 <b>Total Cuties in DB:</b> <code>{total_users}</code>\n"
            f"🔑 <b>Logged-in Users:</b> <code>{logged_in}</code>\n"
            f"🤖 <b>Custom Bots:</b> <code>{custom_bots}</code>\n"
            f"💎 <b>Active VIP (/add):</b> <code>{active_premium}</code>\n"
            f"🔓 <b>Shortener Verified:</b> <code>{active_freemium}</code>\n"
            f"⚡ <b>Active Batches:</b> <code>{active_batches}</code>"
            "</blockquote>",
            parse_mode="html",
        )
    except Exception as e:
        logger.error(f'Error fetching stats: {e}')
        await event.respond(
            f"❌ Error fetching stats: <code>{html.escape(str(e))}</code>",
            parse_mode="html",
        )


@bot_client.on(events.NewMessage(pattern=r'^/status(?:@\w+)?$'))
async def status_handler(event):
    if not await is_private_chat(event):
        await event.respond(
            "🙈 <b>Shh baby!</b> Yeh secret status private chat mein dekho na~",
            parse_mode="html",
        )
        return

    user_id = event.sender_id
    user_data = await get_user_data(user_id)

    session_active = bool(user_data and user_data.get("session_string"))
    bot_active = bool(user_data and user_data.get("bot_token"))

    settings = await get_bot_settings()
    free_lim = settings.get("freemium_limit", 0)
    prem_lim = settings.get("premium_limit", 500)

    if user_id in OWNER_ID:
        premium_status = f"👑 Mere Boss (Lifetime VIP • Limit: {prem_lim})"
    else:
        premium_status = "💔 Abhi verified/VIP nahi ho, jaan~"
        premium_details = await get_premium_details(user_id)
        if premium_details:
            formatted_expiry = format_ist(premium_details["subscription_end"])
            if premium_details.get("verified_via") == "shortener":
                premium_status = f"🌸 Verified (Freemium) till {formatted_expiry} IST • Limit: {free_lim}"
            else:
                premium_status = f"💎 Mere VIP Jaan till {formatted_expiry} IST • Limit: {prem_lim}"

    await event.respond(
        "💖 <b>Dekho Jaan, Tumhara Current Status~</b> 💋\n"
        "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
        "<blockquote>"
        f"🔑 <b>Login Status:</b> {'✅ Mere Kareeb Ho (Active)' if session_active else '❌ Abhi Door Ho (/login karo)'}\n"
        f"🤖 <b>Custom Bot:</b> {'✅ Ready Hai' if bot_active else '❌ Set Nahi (/setbot karo)'}\n"
        f"💎 <b>Plan Status:</b> {html.escape(premium_status)}"
        "</blockquote>\n\n"
        "<i>Kuch bhi update karna ho toh bas bolo, main yahin hoon 😘</i>",
        parse_mode="html",
    )


@bot_client.on(events.NewMessage(pattern=r'^/rem(?:@\w+)?(?:\s|$)'))
async def remove_premium_handler(event):
    user_id = event.sender_id
    if not await is_private_chat(event):
        return
    if user_id not in OWNER_ID:
        return
    args = (event.text or '').split()
    if len(args) != 2:
        await event.respond(
            "✨ <b>Usage:</b> <code>/rem user_id</code>\nExample: <code>/rem 123456789</code>",
            parse_mode="html",
        )
        return
    try:
        target_user_id = int(args[1])
    except ValueError:
        await event.respond("❌ Invalid user ID. Numeric user ID bhejein.")
        return
    if not await has_bot_access(target_user_id):
        await event.respond(
            f"❌ User <code>{target_user_id}</code> ke paas koi active subscription nahi hai.",
            parse_mode="html",
        )
        return
    try:
        target_name = 'Unknown'
        try:
            target_entity = await bot_client.get_entity(target_user_id)
            target_name = get_display_name(target_entity)
        except Exception as e:
            logger.warning(f'Could not get target user name: {e}')
        result = await premium_users_collection.delete_one({'user_id': int(target_user_id)})
        if result.deleted_count > 0:
            invalidate_premium_cache(target_user_id)
            await event.respond(
                f"💔 <b>VIP Access Removed</b>\n"
                f"User: <b>{html.escape(target_name)}</b> (<code>{target_user_id}</code>)",
                parse_mode="html",
            )
            try:
                await bot_client.send_message(
                    target_user_id,
                    "💔 <b>Aww Jaan… Dil Tod Diya?</b> 🥺\n"
                    "┄┄┄┄┄┄┄ ✦ ┄┄┄┄┄┄┄\n"
                    "<blockquote>Admin ne tumhara VIP access hata diya hai… "
                    "par phir se /start ya admin se baat karke mere paas wapas aa sakte ho 💋</blockquote>",
                    parse_mode="html",
                )
            except Exception as e:
                logger.error(f'Could not notify user {target_user_id} about premium removal: {e}')
            await send_log_event(
                app,
                f"➖ <b>VIP Access Removed</b>\n"
                f"👤 <b>User:</b> {html.escape(target_name)} (<code>{target_user_id}</code>)\n"
                f"👑 <b>By Owner:</b> <code>{event.sender_id}</code>",
            )
        else:
            await event.respond(
                f"❌ Failed to remove premium from user <code>{target_user_id}</code>.",
                parse_mode="html",
            )
    except Exception as e:
        logger.error(f'Error removing premium from {target_user_id}: {e}')
        await event.respond(
            f"❌ Error removing premium: <code>{html.escape(str(e))}</code>",
            parse_mode="html",
        )
