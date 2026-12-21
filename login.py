# /// script
# requires-python = ">=3.11"
# dependencies = ["telethon>=1.40"]
# ///
"""Generate a Telethon StringSession to use as the TG_SESSION secret.

Usage: uv run login.py

This logs in locally with phone number + login code (and 2FA password if
enabled), then prints the session string. Treat that string like a password:
it grants full access to the Telegram account.
"""
import asyncio
import json
from pathlib import Path

from telethon import TelegramClient
from telethon.sessions import StringSession

CFG = json.loads((Path(__file__).parent / "config.json").read_text(encoding="utf-8"))


async def main():
    client = TelegramClient(StringSession(), int(CFG["api_id"]), CFG["api_hash"])
    await client.start()  # phone number + login code (+ 2FA password if enabled)
    print("\n========== Copy the line below to the GitHub secret TG_SESSION ==========\n")
    print(client.session.save())
    print("\n=========================================================================\n")
    await client.disconnect()


asyncio.run(main())
