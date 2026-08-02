"""
find_folders.py — Discover Telegram Folder & Channel IDs
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Run this once to find the numeric IDs you need for SIGNALS_FOLDER_ID / NEWS_FOLDER_ID.

Usage (from project root):
    python python-brain/find_folders.py

Requires TELEGRAM_API_ID, TELEGRAM_API_HASH, TELEGRAM_PHONE in environment / .env
"""

import asyncio
import os
import sys
from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.functions.messages import GetDialogFiltersRequest

API_ID   = int(os.environ.get("TELEGRAM_API_ID", "0"))
API_HASH = os.environ.get("TELEGRAM_API_HASH", "")
PHONE    = os.environ.get("TELEGRAM_PHONE", "")
SESSION  = os.environ.get("TELEGRAM_STRING_SESSION", "")


async def main():
    if not API_ID or not API_HASH:
        print("❌ TELEGRAM_API_ID and TELEGRAM_API_HASH must be set in Secrets.")
        sys.exit(1)

    if SESSION:
        client = TelegramClient(StringSession(SESSION), API_ID, API_HASH)
        await client.start()
    else:
        client = TelegramClient("find_folders_session", API_ID, API_HASH)
        await client.start(phone=PHONE)

    print("\n" + "=" * 65)
    print("  TELEGRAM FOLDER FINDER — Gold Blueprint")
    print("=" * 65)

    print("\n📁 DIALOG FILTERS (Telegram Folders):")
    print("-" * 65)
    try:
        result = await client(GetDialogFiltersRequest())
        for f in result.filters:
            if hasattr(f, 'id') and hasattr(f, 'title'):
                peers = getattr(f, 'include_peers', [])
                ids = []
                for p in peers:
                    cid = getattr(p, 'channel_id', None) or \
                          getattr(p, 'chat_id', None) or \
                          getattr(p, 'user_id', None)
                    if cid:
                        ids.append(cid)
                print(f"  Folder ID: {f.id:>10}  |  Title: {f.title:<30}  |  Chats: {ids[:5]}")
    except Exception as e:
        print(f"  Could not fetch folders: {e}")

    print("\n📡 ALL DIALOGS (channels, groups, users):")
    print("-" * 65)
    print(f"  {'ID':>16}  {'Type':<20}  Title")
    print(f"  {'-'*16}  {'-'*20}  -----")
    count = 0
    async for dialog in client.iter_dialogs():
        entity    = dialog.entity
        entity_id = getattr(entity, 'id', 'N/A')
        title     = dialog.title or getattr(entity, 'first_name', 'N/A')
        username  = getattr(entity, 'username', None)
        kind      = type(entity).__name__.replace('Channel', 'Ch').replace('Chat', 'Grp')
        u_str     = f" (@{username})" if username else ""
        print(f"  {str(entity_id):>16}  {kind:<20}  {title}{u_str}")
        count += 1
        if count >= 150:
            print("  ... (showing first 150 dialogs)")
            break

    print("\n" + "=" * 65)
    print("  → Add to Replit Secrets:")
    print("      SIGNALS_FOLDER_ID = <id of signals channel/folder>")
    print("      NEWS_FOLDER_ID    = <id of news channel/folder>")
    print("=" * 65 + "\n")

    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
