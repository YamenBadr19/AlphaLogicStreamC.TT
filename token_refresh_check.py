import os
import urllib.request
import urllib.parse
from dotenv import load_dotenv

load_dotenv('.env')
client_id = os.environ.get('CTRADER_CLIENT_ID', '')
client_secret = os.environ.get('CTRADER_CLIENT_SECRET', '')
refresh_token = os.environ.get('CTRADER_REFRESH_TOKEN', '')

endpoints = [
    'https://api.ctrader.com/oauth/token',
    'https://api.ctrader.com/v1/oauth/token',
    'https://openapi.ctrader.com/oauth/token',
    'https://openapi.ctrader.com/v1/oauth/token',
    'https://demo.ctraderapi.com/oauth/token',
    'https://live.ctraderapi.com/oauth/token',
]

for url in endpoints:
    data = urllib.parse.urlencode({
        'grant_type': 'refresh_token',
        'refresh_token': refresh_token,
        'client_id': client_id,
        'client_secret': client_secret,
    }).encode()
    req = urllib.request.Request(url, data=data, method='POST', headers={'Content-Type': 'application/x-www-form-urlencoded'})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read().decode('utf-8', 'ignore')
            print(url, 'STATUS', r.status)
            print(body[:1000])
            print('---')
    except Exception as e:
        print(url, 'ERR', type(e).__name__, e)
        print('---')
