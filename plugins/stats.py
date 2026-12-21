# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

from shared_client import client as bot_client
from telethon import events
from utils.func import (
    get_bot_settings,
    get_premium_details,
    is_private_chat,
    get_display_name,
    get_user_data,
    has_bot_access,
    invalidate_premium_cache,
    users_collection,
    premium_users_collection,
    utc_now,
    format_ist,
)
from config import OWNER_ID
import logging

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
            "📊 **Bot Statistics**\n\n"
            f"👥 **Users in DB:** {total_users}\n"
            f"🔑 **Logged-in Users:** {logged_in}\n"
            f"🤖 **Custom Bots:** {custom_bots}\n"
            f"💎 **Active Premium (/add):** {active_premium}\n"
            f"🔓 **Shortener Verified (Freemium):** {active_freemium}\n"
            f"⚙️ **Active Batches:** {active_batches}"
        )
    except Exception as e:
        logger.error(f'Error fetching stats: {e}')
        await event.respond(f'❌ Error fetching stats: {e}')


@bot_client.on(events.NewMessage(pattern=r'^/status(?:@\w+)?$'))
async def status_handler(event):
    if not await is_private_chat(event):
        await event.respond("This command can only be used in private chats for security reasons.")
        return

    user_id = event.sender_id
    user_data = await get_user_data(user_id)

    session_active = bool(user_data and user_data.get("session_string"))
    bot_active = bool(user_data and user_data.get("bot_token"))

    settings = await get_bot_settings()
    free_lim = settings.get("freemium_limit", 0)
    prem_lim = settings.get("premium_limit", 500)

    if user_id in OWNER_ID:
        premium_status = f"👑 Owner (Lifetime Premium, Limit: {prem_lim})"
    else:
        premium_status = "❌ Not verified / Not a premium member"
        premium_details = await get_premium_details(user_id)
        if premium_details:
            formatted_expiry = format_ist(premium_details["subscription_end"])
            if premium_details.get("verified_via") == "shortener":
                premium_status = f"🔓 Verified (Freemium) until {formatted_expiry} (IST) — Limit: {free_lim}"
            else:
                premium_status = f"💎 Premium until {formatted_expiry} (IST) — Limit: {prem_lim}"

    await event.respond(
        "**Your current status:**\n\n"
        f"**Login Status:** {'✅ Active' if session_active else '❌ Inactive'}\n"
        f"**Custom Bot:** {'✅ Configured' if bot_active else '❌ Not set'}\n"
        f"**Premium:** {premium_status}"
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
        await event.respond('Usage: /rem user_id\nExample: /rem 123456789')
        return
    try:
        target_user_id = int(args[1])
    except ValueError:
        await event.respond('❌ Invalid user ID. Please provide a valid numeric user ID.')
        return
    if not await has_bot_access(target_user_id):
        await event.respond(f'❌ User {target_user_id} does not have an active subscription.')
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
                f'✅ Premium subscription successfully removed from {target_name} ({target_user_id}).'
            )
            try:
                await bot_client.send_message(
                    target_user_id,
                    '⚠️ Your premium subscription has been removed by the administrator.'
                )
            except Exception as e:
                logger.error(f'Could not notify user {target_user_id} about premium removal: {e}')
        else:
            await event.respond(f'❌ Failed to remove premium from user {target_user_id}.')
    except Exception as e:
        logger.error(f'Error removing premium from {target_user_id}: {e}')
        await event.respond(f'❌ Error removing premium: {str(e)}')