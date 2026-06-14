"""
generate_session.py — Telegram StringSession Generator
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Run this ONCE on any machine to generate a reusable StringSession.
Paste the output into Replit Secrets as TELEGRAM_STRING_SESSION.

Usage (from project root):
  python python-brain/generate_session.py

Requires: TELEGRAM_API_ID, TELEGRAM_API_HASH, TELEGRAM_PHONE in env / .env
"""

import asyncio
import os
import sys
from pathlib import Path

try:
    from telethon import TelegramClient
    from telethon.sessions import StringSession
except ImportError:
    print("Telethon not installed. Run:  pip install telethon")
    sys.exit(1)

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


def _prompt(env_key: str, label: str) -> str:
    val = os.environ.get(env_key, "").strip()
    if val:
        print(f"  {label}: ✓ (from environment)")
        return val
    return input(f"  Enter {label}: ").strip()


async def generate():
    print()
    print("━" * 58)
    print("  Gold Blueprint — Telegram StringSession Generator")
    print("━" * 58)
    print()

    api_id   = int(_prompt("TELEGRAM_API_ID",   "TELEGRAM_API_ID  (integer)"))
    api_hash = _prompt("TELEGRAM_API_HASH",      "TELEGRAM_API_HASH")
    phone    = _prompt("TELEGRAM_PHONE",         "TELEGRAM_PHONE  (e.g. +12025551234)")
    print()
    print("  Connecting to Telegram...")

    async with TelegramClient(StringSession(), api_id, api_hash) as client:
        await client.start(phone=phone)
        me      = await client.get_me()
        session = client.session.save()

    print()
    print("━" * 58)
    print(f"  ✅ Authenticated as: {me.first_name} (@{getattr(me,'username','N/A')})")
    print("━" * 58)
    print()
    print("  YOUR STRING SESSION — copy everything on the line below:")
    print()
    print(session)
    print()
    print("━" * 58)
    print("  NEXT STEPS:")
    print("  1. Copy the long string above")
    print("  2. Replit → Secrets → TELEGRAM_STRING_SESSION → paste")
    print("  3. Start the bot: python watchdog.py")
    print("━" * 58)
    print()

    out = Path(__file__).parent.parent / "session_backup.txt"
    try:
        out.write_text(session)
        print(f"  Backup saved to: {out.name}")
        print("  ⚠️  Delete this file after copying to Secrets!")
    except OSError:
        pass


if __name__ == "__main__":
    try:
        asyncio.run(generate())
    except KeyboardInterrupt:
        print("\nCancelled.")
        sys.exit(0)
