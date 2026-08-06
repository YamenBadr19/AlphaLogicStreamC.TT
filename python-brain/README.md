# AlphaLogicStreamC.TT — Python Brain 🧠

بوت تداول ذهب مستقل يعمل على مدار الساعة متصلاً بـ **cTrader** و**Telegram**.

---

## المكونات الرئيسية

| الملف | الوصف |
|-------|-------|
| `main.py` | نقطة الدخول — يشغّل 11 coroutine بالتوازي |
| `ctrader_api.py` | اتصال TCP مباشر بـ cTrader Open API (Protobuf) |
| `telegram_listener.py` | يستقبل إشارات التداول وأوامر التحكم من Telegram |
| `risk_manager.py` | إدارة المخاطر الذكية — TP1/TP2 + التأمين المبكر |
| `pause_manager.py` | وضع الأمان — إيقاف مؤقت / دائم مع أزرار Inline |
| `channel_reporter.py` | إرسال تقارير الصفقات إلى قناة Telegram |
| `balance_manager.py` | مراقبة الرصيد والأسهم |
| `market_data_feed.py` | بيانات السوق اللحظية (yfinance) |
| `signal_parser.py` | تحليل إشارات التداول العربية والإنجليزية |
| `market_analyzer.py` | 5 فلاتر تحليل فني قبل فتح الصفقة |
| `control_bot.py` | تقارير حالة دورية عبر Telegram |

---

## ميزات إدارة المخاطر الجديدة

### 1. التأمين المبكر — Early Breakeven (للأهداف الطويلة)
- إذا كان TP1 أبعد من **150 نقطة**: يعتبر هدفاً طويلاً
- عند ربح **50 نقطة** → ينتقل SL تلقائياً إلى نقطة الدخول
- لا يرجع SL للوراء أبداً — **مبدأ الأفضلية دائماً**

```python
# في risk_manager.py
EARLY_BE_ACTIVE       = True   # تفعيل/تعطيل التأمين المبكر
BE_TRIGGER_PIPS       = 50     # نقاط الربح لتفعيل التأمين المبكر
LONG_TARGET_THRESHOLD = 150    # الحد بالنقاط لاعتبار الهدف طويلاً
PARTIAL_CLOSE_RATIO   = 0.5    # نسبة الإغلاق الجزئي عند ضرب الهدف (50%)
```

### 2. سلّم الأهداف — TP Ladder (للأهداف العادية)
- عند ضرب **TP1** → إغلاق جزئي 50% + SL ينتقل إلى نقطة الدخول
- (TP2 يُدار تلقائياً عبر BreakEvenMonitor الحالي)

---

## أوامر التحكم عبر Telegram

### إدارة الصفقات
| الأمر | المصدر | الإجراء |
|-------|---------|---------|
| `إغلاق الكل` / `إيقاف للجميع` | دردشة خاصة / قناة رئيسية | إغلاق جميع الصفقات |
| `إغلاق الكل` / `إيقاف للجميع` | قناة خارجية | إغلاق صفقات هذه القناة فقط |
| `تأمين` / `يأمن` | أي مصدر | SL → نقطة الدخول لصفقات القناة |
| رد على إشارة + `سكرها` / `إغلاق` | أي مصدر | إغلاق تلك الصفقة تحديداً |
| رد على إشارة + `تأمين` | أي مصدر | BE لتلك الصفقة تحديداً |

### الإيقاف المؤقت (Pause Mode)
| الأمر | الإجراء |
|-------|---------|
| `/pause 2h` | إيقاف مؤقت لمدة ساعتين |
| `/pause 30m` | إيقاف مؤقت لمدة 30 دقيقة |
| `/pause 1d` | إيقاف مؤقت ليوم كامل |
| `/pause infinite` | إيقاف دائم حتى إشعار آخر |
| `ايقاف حتى اشعار اخر` | إيقاف دائم حتى إشعار آخر |
| `/resume` | استئناف فوري |

عند الإيقاف وتوجد صفقات مفتوحة → يُرسَل زر Inline:
- ❌ إغلاق جميع الصفقات المفتوحة
- 🔓 ترك الصفقات الحالية مفتوحة
- 🟢 إلغاء الإيقاف والعودة للتشغيل فوراً

### أوامر الاختبار
| الأمر | الإجراء |
|-------|---------|
| `/testbuy` / `تجربة شراء` | فتح صفقة اختبار XAUUSD BUY 0.01L |

---

## متغيرات البيئة المطلوبة

```env
CTRADER_CLIENT_ID=...
CTRADER_CLIENT_SECRET=...
CTRADER_ACCESS_TOKEN=...
CTRADER_ACCOUNT_ID=47194631
CTRADER_MODE=demo               # أو live

TELEGRAM_API_ID=...
TELEGRAM_API_HASH=...
TELEGRAM_STRING_SESSION=...
TELEGRAM_BOT_TOKEN=...          # للأزرار الـ Inline

TEST_CHANNEL_ID=-1003923468637  # قناة التقارير الرئيسية
SIGNALS_FOLDER_ID=0             # 0 = استقبال من كل المحادثات
```

---

## تشغيل البوت

```bash
cd ..
py -m pip install -r requirements.txt
py watchdog.py
```

في Windows، شغّل هذه الأوامر من جذر المستودع بعد تفعيل البيئة الافتراضية.
راجع [دليل Windows](../docs/WINDOWS_SETUP.md) للإعداد الكامل. لا تشغّل
`main.py` مباشرة في الإنتاج لأنه يتجاوز الإشراف والاسترداد في
`watchdog.py`.

---

## الـ Coroutines الـ 11 الموازية

1. `MarketDataFeed` — بيانات XAUUSD اللحظية (60 ثانية)
2. `TelegramListener` — يستقبل الإشارات والأوامر
3. `MarketAnalyzer` — 5 فلاتر تحليل فني
4. `CTraderOpenAPI` — الاتصال المستمر بالوسيط
5. `ExecutionBridge` — تنفيذ الإشارات مع سجل audit
6. `BreakEvenMonitor` — مراقبة Tier1/2 + trailing stop
7. `RiskManager` — TP1/TP2 + Early BE (جديد)
8. `BalanceManager` — مراقبة الرصيد كل 30 ثانية
9. `ControlBot` — تقارير الحالة الدورية
10. `_heartbeat_loop` — watchdog liveness
11. `_market_data_sync_loop` — مزامنة بيانات السوق كل 5 ثوانٍ
