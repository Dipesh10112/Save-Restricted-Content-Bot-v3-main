# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

import asyncio
import importlib
import os
import sys
import traceback
from pathlib import Path
import aiohttp

# Create and bind one event loop BEFORE importing Pyrogram, Telethon, or Motor
# so every client/DB object stays attached to the exact same loop.
try:
    import uvloop
    _loop = uvloop.new_event_loop()
except ImportError:
    _loop = asyncio.new_event_loop()
asyncio.set_event_loop(_loop)

from shared_client import start_client, stop_clients  # noqa: E402
from utils.func import ensure_indexes  # noqa: E402

PLUGIN_DIR = Path(__file__).resolve().parent / "plugins"


async def load_plugins():
    if not PLUGIN_DIR.is_dir():
        raise FileNotFoundError(f"Plugin directory not found: {PLUGIN_DIR}")

    plugins = sorted(
        f[:-3]
        for f in os.listdir(PLUGIN_DIR)
        if f.endswith(".py") and f != "__init__.py"
    )

    loaded = []
    for plugin in plugins:
        print(f"Loading plugin: {plugin}", flush=True)
        module = importlib.import_module(f"plugins.{plugin}")
        loaded.append((plugin, module))
    return loaded


async def run_plugin_hooks(loaded):
    for plugin, module in loaded:
        run_fn = getattr(module, f"run_{plugin}_plugin", None)
        if callable(run_fn):
            print(f"Running {plugin} plugin...", flush=True)
            await run_fn()


async def _keep_alive_loop(stop_event: asyncio.Event):
    base_url = (os.getenv("KEEP_ALIVE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if not base_url:
        return
    ping_url = f"{base_url}/health"
    interval = 600  # 10 minutes
    print(f"Keep-alive ping enabled for: {ping_url}", flush=True)
    timeout = aiohttp.ClientTimeout(total=10)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        while not stop_event.is_set():
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=interval)
                break
            except asyncio.TimeoutError:
                pass
            try:
                async with session.get(ping_url) as resp:
                    print(f"Keep-alive ping -> {resp.status}", flush=True)
            except Exception as e:
                print(f"Keep-alive ping failed: {e}", flush=True)


async def main():
    stop_event = asyncio.Event()
    keep_alive_task = None
    try:
        # Register all decorators BEFORE starting clients so no handlers/updates are missed.
        loaded = await load_plugins()
        await start_client()
        await ensure_indexes()
        await run_plugin_hooks(loaded)
        keep_alive_task = asyncio.create_task(_keep_alive_loop(stop_event))
        print("Bot is running...", flush=True)
        await stop_event.wait()
    finally:
        stop_event.set()
        if keep_alive_task is not None:
            keep_alive_task.cancel()
            try:
                await keep_alive_task
            except (asyncio.CancelledError, Exception):
                pass
        await stop_clients()


if __name__ == "__main__":
    print("Starting clients ...", flush=True)
    try:
        _loop.run_until_complete(main())
    except KeyboardInterrupt:
        print("Shutting down...", flush=True)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
    finally:
        try:
            _loop.close()
        except Exception:
            pass
