# تشغيل Gold Blueprint على Windows

هذا الدليل هو المرجع لتشغيل البوت محلياً على Windows. شغّل الأوامر من
**جذر المستودع**، ولا تشغّل `python-brain/main.py` مباشرة في الإنتاج؛
`watchdog.py` يشغّل الـbrain ويراقبه ويعيد تشغيله عند توقفه.

## المتطلبات

- Windows 10 أو 11
- Python 3.11 إلى 3.13 (64-bit) من
  [python.org](https://www.python.org/downloads/windows/) مع اختيار
  **Add Python to PATH**
- اتصال إنترنت يمكنه الوصول إلى Telegram وcTrader Open API
- حساب cTrader تجريبي أثناء الإعداد الأول

لا يحتاج هذا المشروع إلى `pywin32`. تعتمد المكتبات على عجلات Windows
المتاحة عبر `pip`، ويستخدم ملف النبض مجلد Windows المؤقت تلقائياً.

## التثبيت

افتح PowerShell من جذر المستودع:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install --upgrade pip
py -m pip install -r requirements.txt
Copy-Item .env.example .env
```

إذا حظر PowerShell تفعيل البيئة الافتراضية، نفّذ هذا الأمر **في نافذة
PowerShell الحالية فقط** ثم أعد أمر التفعيل:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

## إعداد `.env`

افتح `.env` ولا ترفعه إلى Git. يلزم دائماً:

```env
TELEGRAM_API_ID=12345678
TELEGRAM_API_HASH=your_telegram_api_hash
TELEGRAM_PHONE=+1234567890
```

للتنفيذ المباشر عبر cTrader Open API، أضف أيضاً:

```env
CTRADER_ACCESS_TOKEN=your_access_token
CTRADER_ACCOUNT_ID=123456789
CTRADER_CLIENT_ID=your_client_id
CTRADER_CLIENT_SECRET=your_client_secret
CTRADER_MODE=demo
ALLOW_LIVE_TRADING=false
DRY_RUN=false
```

ابدأ بـ `CTRADER_MODE=demo`. لا تضبط `ALLOW_LIVE_TRADING=true` قبل
التحقق من البوت على حساب تجريبي.

## إعداد Telegram مرة واحدة

مع تفعيل البيئة الافتراضية، أنشئ جلسة Telegram ثم انسخ القيمة الناتجة إلى
`TELEGRAM_STRING_SESSION` في `.env`:

```powershell
py python-brain\setup_session.py
```

لاستعراض المجلدات والقنوات وملء `SIGNALS_FOLDER_ID` و`NEWS_FOLDER_ID`:

```powershell
py python-brain\find_folders.py
```

## التشغيل والمراقبة

شغّل البوت في نافذة PowerShell:

```powershell
py watchdog.py
```

وفي نافذة ثانية، بعد تفعيل البيئة الافتراضية، راقب الحالة:

```powershell
py status.py --watch
```

يسجل البوت إلى `gold_blueprint.log`، ويسجل الـwatchdog إلى `watchdog.log`.
ملف النبض مشترك في مجلد Windows المؤقت؛ لا تنشئ `/tmp` أو تعدّل مساره.

## التحقق قبل التشغيل الحقيقي

```powershell
py status.py --json
py -m pytest validation
```

إذا ظهر `Connection refused` من cTrader، تحقق من صلاحية
`CTRADER_ACCESS_TOKEN` وبيانات العميل والمنفذ `5035`، وابقَ في وضع
`demo` حتى يصبح الاتصال سليماً.
