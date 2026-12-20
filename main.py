# Copyright (c) 2025 devgagan : https://github.com/devgaganin.  
# Licensed under the GNU General Public License v3.0.  
# See LICENSE file in the repository root for full license text.

import asyncio
import importlib
import os
import sys
import traceback
from pathlib import Path
from shared_client import start_client, stop_clients
from utils.func import ensure_indexes

PLUGIN_DIR = Path(__file__).resolve().parent / "plugins"


async def load_and_run_plugins():
    await start_client()
    await ensure_indexes()
    if not PLUGIN_DIR.is_dir():
        raise FileNotFoundError(f"Plugin directory not found: {PLUGIN_DIR}")

    plugins = sorted(
        f[:-3]
        for f in os.listdir(PLUGIN_DIR)
        if f.endswith(".py") and f != "__init__.py"
    )

    for plugin in plugins:
        module = importlib.import_module(f"plugins.{plugin}")
        run_fn = getattr(module, f"run_{plugin}_plugin", None)
        if callable(run_fn):
            print(f"Running {plugin} plugin...")
            await run_fn()


async def main():
    stop_event = asyncio.Event()
    try:
        await load_and_run_plugins()
        print("Bot is running...")
        await stop_event.wait()
    finally:
        await stop_clients()


if __name__ == "__main__":
    print("Starting clients ...")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Shutting down...")
    except Exception:
        traceback.print_exc()
        sys.exit(1)
