# دليل تشغيل Gold Blueprint Trading Bot

هذا الملف يشرح طريقة تشغيل البوت على السحابة أو على الكمبيوتر المحلي، مع اختيار الحساب التجريبي أو الحقيقي بشكل آمن.

## 1. أوضاع التشغيل

### حساب تجريبي Demo

استخدم هذا الوضع أثناء الاختبار:

```env
CTRADER_MODE=demo
ALLOW_LIVE_TRADING=false
DRY_RUN=false
```

### حساب حقيقي Live

لا تستخدم هذا الوضع إلا بعد نجاح الاختبارات على الحساب التجريبي:

```env
CTRADER_MODE=live
ALLOW_LIVE_TRADING=true
DRY_RUN=false
```

### مراقبة فقط بدون تنفيذ صفقات

```env
DRY_RUN=true
```

في هذا الوضع يحلل البوت الإشارات ويسجل الأمر المتوقع، لكنه لا يرسل صفقة إلى cTrader.

## 2. المتغيرات المطلوبة

ضع هذه القيم في `.env` محليًا أو في Secrets على السحابة:

```env
TELEGRAM_API_ID=
TELEGRAM_API_HASH=
TELEGRAM_PHONE=
TELEGRAM_STRING_SESSION=
SIGNALS_FOLDER_ID=

CTRADER_ACCESS_TOKEN=
CTRADER_REFRESH_TOKEN=
CTRADER_ACCOUNT_ID=
CTRADER_CLIENT_ID=
CTRADER_CLIENT_SECRET=
CTRADER_MODE=demo
ALLOW_LIVE_TRADING=false
DRY_RUN=false
```

اختياري:

```env
TELEGRAM_BOT_TOKEN=
CONTROL_BOT_CHAT_ID=
PRIVATE_CHANNEL_ID=
NEWS_FOLDER_ID=
LOG_LEVEL=INFO
```

## 3. التشغيل على الكمبيوتر المحلي

### المتطلبات

- Python 3.11 إلى 3.13
- اتصال إنترنت مستقر
- بيانات Telegram API
- بيانات cTrader Open API

### الخطوات

Windows PowerShell:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
py -m pip install --upgrade pip
py -m pip install -r requirements.txt
Copy-Item .env.example .env
```

لإصلاح خطأ سياسة تنفيذ PowerShell، نفّذ مرة واحدة في النافذة الحالية:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

أكمل قيم `.env` كما في [دليل Windows](docs/WINDOWS_SETUP.md)، ثم شغّل
المشرف بدلاً من تشغيل الـbrain مباشرة:

لتوليد جلسة Telegram:

```powershell
py python-brain\setup_session.py
```

لاكتشاف قنوات أو مجلدات Telegram:

```powershell
py python-brain\find_folders.py
```

شغّل البوت:

```powershell
py watchdog.py
```

للمراقبة من نافذة ثانية: `py status.py --watch`.

## 4. التشغيل على السحابة

يمكن تشغيل البوت على Replit أو VPS أو أي خدمة Cloud تدعم Python.

### الخطوات العامة

1. ارفع المشروع إلى السحابة.
2. أضف المتغيرات في قسم Secrets أو Environment Variables.
3. ثبّت المتطلبات:

```bash
pip install -r requirements.txt
```

4. شغّل:

```bash
python watchdog.py
```

### ملاحظات مهمة للسحابة

- لا ترفع ملف `.env` إلى Git.
- استخدم Secrets بدلًا من حفظ التوكنات داخل الملفات.
- تأكد أن الاتصال إلى cTrader Open API مسموح على المنفذ `5035`.
- الحساب التجريبي هو الوضع الآمن الافتراضي.

## 5. أوامر Control Bot

إذا أضفت `TELEGRAM_BOT_TOKEN` و `CONTROL_BOT_CHAT_ID` يمكنك استخدام:

```text
/status
/balance
/positions
/news
/pause
/resume
/stats
```

يعرض `/status` الوضع الحالي:

```text
Mode: DEMO أو LIVE
Live Allowed: YES أو NO
Dry Run: ON أو OFF
```

## 6. تشخيص الأخطاء الشائعة

| الخطأ | السبب المحتمل | الحل |
|---|---|---|
| `Connection refused` | مشكلة اتصال بـ cTrader API أو المنفذ مغلق | تحقق من الإنترنت، `CTRADER_MODE`، والمنفذ `5035` |
| `ModuleNotFoundError` | مكتبة ناقصة | نفّذ `pip install -r requirements.txt` |
| `KeyError` أو `None` | متغير بيئة ناقص | راجع `.env` أو Secrets |
| خطأ قراءة `.env` | تنسيق خاطئ | استخدم `KEY=value` بدون مسافات غريبة |
| `Token expired` | انتهاء Access Token | استخدم `CTRADER_REFRESH_TOKEN` |
| `No signal found` | خطأ في قناة Telegram | شغّل `python python-brain/find_folders.py` |

## 7. قواعد الأمان

- ابدأ دائمًا بـ `CTRADER_MODE=demo`.
- لا تجعل `ALLOW_LIVE_TRADING=true` إلا بعد اختبار كافٍ.
- استخدم `DRY_RUN=true` عند تجربة إعدادات جديدة.
- لا تشارك التوكنات أو ملف `.env`.
- راقب السجل `gold_blueprint.log` بعد التشغيل.
