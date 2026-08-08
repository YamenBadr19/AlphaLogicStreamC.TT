import asyncio
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'python-brain'))

load_dotenv(ROOT / '.env')

logging.basicConfig(level=logging.INFO)

from ctrader_api import CTraderOpenAPI

class Sig:
    pass

async def main():
    s = Sig()
    s.symbol = 'PAXGUSD'
    s.side = 'BUY'
    s.volume = 0.01
    s.stop_loss = None
    s.take_profit = None
    s.signal_id = 'live-test-1'
    s.telegram_chat_id = 1

    api = CTraderOpenAPI()
    print('CONNECTING...')
    auth_ok = await api._connect_and_auth()
    print('AUTH_OK', auth_ok, 'connected', api._connected, 'authenticated', api._authenticated)
    if auth_ok:
        exec_ok = await api.execute_signal(s)
        print('EXEC_OK', exec_ok)
        await asyncio.sleep(5)
    await api.stop()

asyncio.run(main())
