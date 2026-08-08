"""
market_analyzer.py — محلل الإشارات الذكي مع تقارير الرفض الفورية
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
الفلاتر (بالترتيب):
  1. التحقق الأساسي      — وجود Symbol/SL/TP/Entry
  2. RSI                  — منع BUY > 70 (تشبع شرائي) و SELL < 30 (تشبع بيعي)
  3. الأخبار العنيفة     — حظر ±15 دقيقة من أي خبر High Impact
  4. الاسبريد/التذبذب   — رفض عند ATR مرتفع بشكل غير طبيعي
  5. نسبة المخاطرة/الربح — RR ≥ 1:1
  6. رصيد الحساب         — can_trade()

عند رفض أي إشارة → تقرير فوري يُرسَل للمالك عبر channel_reporter يوضح:
  - مصدر القناة
  - نص الرسالة الأصلي
  - سبب الرفض الدقيق
"""

import asyncio
import logging
from asyncio import Queue
from typing import Dict, Any, Optional, Tuple
from datetime import datetime, timezone

from smart_filter_engine import SmartFilterEngine

logger = logging.getLogger('analyzer')

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# إعدادات الفلاتر — يمكن تعديلها دون إعادة تشغيل البوت
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

RSI_OVERBOUGHT     = 70     # حد التشبع الشرائي — BUY مرفوض فوق هذا الحد
RSI_OVERSOLD       = 30     # حد التشبع البيعي — SELL مرفوض تحت هذا الحد
MIN_RISK_REWARD    = 1.0    # أدنى نسبة مخاطرة/ربح مقبولة
ATR_SPIKE_MULT     = 2.5    # مضاعف ATR للكشف عن تذبذب غير طبيعي (اسبريد عالٍ)
ATR_XAUUSD_MAX     = 200.0  # أقصى ATR مقبول لـ XAUUSD (دولار) — فوقه: اسبريد عالٍ
MARKET_GUARD_MINUTES = 15
US_MARKET_OPEN_HOUR_UTC   = 13
US_MARKET_OPEN_MIN_UTC    = 30
US_MARKET_CLOSE_HOUR_UTC  = 20
US_MARKET_CLOSE_MIN_UTC   = 0


class MarketAnalyzer:
    """
    محلل الإشارات — 6 فلاتر متتابعة.
    عند رفض أي إشارة يُرسَل تقرير فوري للمالك.
    """

    def __init__(
        self,
        signal_queue:    Queue,
        news_queue:      Queue,
        validated_queue: Queue,
        balance_manager  = None,
        news_feed        = None,   # مصدر فلتر الأخبار
        channel_reporter = None,   # لإرسال تقارير الرفض
        market_feed      = None,   # لقراءة بيانات السوق المباشرة
    ):
        self.signal_queue    = signal_queue
        self.news_queue      = news_queue
        self.validated_queue = validated_queue
        self.balance_manager = balance_manager
        self.news_feed       = news_feed
        self.channel_reporter = channel_reporter
        self.market_feed     = market_feed

        self._market_data: Dict[str, Any] = {}
        self._smart_filter = SmartFilterEngine()

        logger.info(
            f"MarketAnalyzer initialized | "
            f"RSI={RSI_OVERSOLD}-{RSI_OVERBOUGHT} | "
            f"MinRR={MIN_RISK_REWARD} | ATR_spike_mult={ATR_SPIKE_MULT}"
        )

    def update_market_data(self, data: Dict[str, Any]):
        """تحديث بيانات السوق — يُستدعى كل 5 ثوانٍ من main."""
        self._market_data = data

    @staticmethod
    def _to_utc(ts_value: Any) -> datetime:
        if isinstance(ts_value, datetime):
            if ts_value.tzinfo is None:
                return ts_value.replace(tzinfo=timezone.utc)
            return ts_value.astimezone(timezone.utc)
        if isinstance(ts_value, str):
            text = ts_value.strip().replace("Z", "+00:00")
            try:
                parsed = datetime.fromisoformat(text)
            except ValueError:
                return datetime.now(timezone.utc)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc)
        return datetime.now(timezone.utc)

    # ── الحلقة الرئيسية ───────────────────────────────────────────

    async def run(self):
        logger.info("MarketAnalyzer started")
        while True:
            try:
                signal = await asyncio.wait_for(
                    self.signal_queue.get(),
                    timeout=60.0
                )
                await self._analyze_signal(signal)
            except asyncio.TimeoutError:
                pass
            except Exception as e:
                logger.error(f"Analyzer error: {e}", exc_info=True)
                await asyncio.sleep(1)

    # ── تحليل الإشارة ────────────────────────────────────────────

    async def _analyze_signal(self, signal: Dict[str, Any]):
        symbol  = signal.get("symbol", "؟")
        side    = "BUY" if signal.get("buy") else "SELL"
        chat_id = signal.get("telegram_chat_id", 0)

        logger.info(f"🔬 تحليل إشارة | {symbol} {side} | من chat={chat_id}")

        # ── تجاوز الفلاتر لقناة الاختبار ────────────────────────────
        if signal.get("bypass_filters"):
            logger.info(
                f"🟣 تجاوز كل الفلاتر | {symbol} {side} | قناة الاختبار"
            )
            signal['analyzed_at']      = datetime.now(timezone.utc).isoformat()
            signal['confluence_level'] = 0
            await self.validated_queue.put(signal)
            if self.channel_reporter:
                try:
                    await self.channel_reporter.report_bypass_executed(signal)
                except Exception as e:
                    logger.error(f"Bypass report failed: {e}")
            return

        # قائمة الفلاتر: كل فلتر يُرجع (passed: bool, reason: str, filter_name: str)
        filters = [
            self._f1_basic,
            self._f2_rsi,
            self._f3_news,
            self._f_market_boundaries,
            self._f4_spread,
            self._f5_risk_reward,
            self._f6_balance,
            self._f7_smart_filter,
        ]

        for f in filters:
            try:
                passed, reason, fname = f(signal)
            except Exception as e:
                passed, reason, fname = False, f"خطأ في الفلتر: {e}", f.__name__

            if not passed:
                logger.warning(
                    f"❌ إشارة مرفوضة | {symbol} {side} | "
                    f"فلتر: {fname} | سبب: {reason}"
                )
                await self._send_rejection_report(signal, reason, fname)
                return

        # ✅ جميع الفلاتر اجتازت
        signal['analyzed_at']      = datetime.now(timezone.utc).isoformat()
        signal['market_price_utc'] = self._market_data.get('current_price', 0.0)
        # Fix (market_analyzer.py:L167): normalize incoming signal timestamp to UTC once before downstream comparisons.
        signal['received_at_utc']  = self._to_utc(signal.get('received_at')).isoformat()
        signal['confluence_level'] = len(filters)
        await self.validated_queue.put(signal)
        logger.info(f"✅ إشارة معتمدة | {symbol} {side} → قائمة التنفيذ")

    # ── الفلتر 1: التحقق الأساسي ─────────────────────────────────

    def _f1_basic(self, s: dict) -> Tuple[bool, str, str]:
        required = ['symbol', 'buy', 'entry_price', 'stop_loss', 'take_profit']
        missing  = [k for k in required if s.get(k) is None]
        if missing:
            return False, f"بيانات ناقصة: {missing}", "basic_validation"
        if s.get('entry_price', 0) <= 0:
            return False, "سعر الدخول غير صالح", "basic_validation"
        return True, "", "basic_validation"

    # ── الفلتر 2: RSI ─────────────────────────────────────────────

    def _f2_rsi(self, s: dict) -> Tuple[bool, str, str]:
        """
        يمنع BUY عند RSI > 70 (تشبع شرائي خطر).
        يمنع SELL عند RSI < 30 (تشبع بيعي خطر).
        يستخدم RSI من بيانات السوق اللحظية.
        """
        rsi = self._market_data.get('rsi_14', 50.0)

        # إذا لم تتوفر بيانات RSI بعد — نمرر
        if rsi == 50.0 and not self._market_data:
            logger.debug("RSI filter: لا توجد بيانات بعد — تجاوز الفلتر")
            return True, "", "rsi_filter"

        is_buy = s.get('buy', True)

        if is_buy and rsi >= RSI_OVERBOUGHT:
            return (
                False,
                f"الصفقة خطرة — تشبع شرائي | RSI={rsi:.1f} > {RSI_OVERBOUGHT} "
                f"(منطقة مشبعة شراءً على الفريم اللحظي)",
                "rsi_filter"
            )

        if not is_buy and rsi <= RSI_OVERSOLD:
            return (
                False,
                f"الصفقة خطرة — تشبع بيعي | RSI={rsi:.1f} < {RSI_OVERSOLD} "
                f"(منطقة مشبعة بيعاً على الفريم اللحظي)",
                "rsi_filter"
            )

        logger.debug(f"RSI filter ✓ | RSI={rsi:.1f}")
        return True, "", "rsi_filter"

    # ── الفلتر 3: الأخبار الاقتصادية ─────────────────────────────

    def _f3_news(self, s: dict) -> Tuple[bool, str, str]:
        """
        حظر الصفقات خلال نافذة ±15 دقيقة من أخبار High Impact.
        يعتمد على news_feed.is_high_impact_window().
        """
        if self.news_feed is None:
            return True, "", "news_filter"

        try:
            blocked = self.news_feed.is_high_impact_window()
        except Exception as e:
            logger.warning(f"News filter check failed: {e}")
            return True, "", "news_filter"   # لا نحجب عند خطأ في API الأخبار

        if blocked:
            return (
                False,
                "فترة حظر الأخبار العنيفة | يوجد خبر High Impact اقتصادي "
                f"خلال نافذة ±{getattr(self.news_feed, 'NEWS_WINDOW_MIN', 15)} دقيقة",
                "news_filter"
            )

        return True, "", "news_filter"

    # ── الفلتر 4: الاسبريد / التذبذب العالي ─────────────────────

    def _f4_spread(self, s: dict) -> Tuple[bool, str, str]:
        """
        يكشف التذبذب غير الطبيعي (الاسبريد العالي) عبر مؤشر ATR.
        عندما يرتفع ATR كثيراً عن المعتاد → الأسواق غير مستقرة.
        لـ XAUUSD: ATR > 200 دولار = تذبذب حاد.
        """
        atr   = self._market_data.get('atr_14', 0.0)
        price = self._market_data.get('current_price', 0.0)
        sym   = s.get('symbol', 'XAUUSD').upper()

        if atr <= 0 or price <= 0:
            return True, "", "spread_filter"   # لا توجد بيانات — تجاوز

        # للذهب: حد مطلق
        if 'XAU' in sym or 'GOLD' in sym:
            if atr > ATR_XAUUSD_MAX:
                return (
                    False,
                    f"الاسبريد مرتفع جداً — تذبذب غير مستقر | "
                    f"ATR الحالي=${atr:.1f} (الحد=${ATR_XAUUSD_MAX:.0f}$) "
                    f"— أسواق مضطربة، الاسبريد غير آمن",
                    "spread_filter"
                )

        # لبقية الأزواج: نسبي (% من السعر)
        atr_pct = (atr / price) * 100
        if atr_pct > 2.0:   # أكثر من 2% من السعر = تذبذب حاد
            return (
                False,
                f"الاسبريد مرتفع جداً — تذبذب غير مستقر | "
                f"ATR={atr_pct:.2f}% من السعر (الحد=2%)",
                "spread_filter"
            )

        return True, "", "spread_filter"

    # ── فلتر حدود افتتاح/إغلاق السوق ──────────────────────────────

    def _f_market_boundaries(self, s: dict) -> Tuple[bool, str, str]:
        symbol = str(s.get('symbol', 'XAUUSD')).upper()
        now_utc = self._to_utc(s.get('received_at') or s.get('analyzed_at'))
        hour = now_utc.hour
        minute = now_utc.minute
        current_m = hour * 60 + minute

        open_m  = US_MARKET_OPEN_HOUR_UTC * 60 + US_MARKET_OPEN_MIN_UTC
        close_m = US_MARKET_CLOSE_HOUR_UTC * 60 + US_MARKET_CLOSE_MIN_UTC

        # Fix (market_analyzer.py:L271): enforce UTC market-boundary guard in first/last 15 minutes around session.
        if any(k in symbol for k in ("US30", "US500", "SPX", "NAS", "DJ", "AAPL", "TSLA", "NVDA")):
            in_open_guard  = open_m <= current_m < (open_m + MARKET_GUARD_MINUTES)
            in_close_guard = (close_m - MARKET_GUARD_MINUTES) <= current_m < close_m
            if in_open_guard or in_close_guard:
                return (
                    False,
                    f"نافذة حظر السوق (UTC) ±15 دقيقة حول الافتتاح/الإغلاق | الوقت={hour:02d}:{minute:02d}",
                    "market_boundary_filter"
                )

        return True, "", "market_boundary_filter"

    # ── الفلتر 5: نسبة المخاطرة / الربح ──────────────────────────

    def _f5_risk_reward(self, s: dict) -> Tuple[bool, str, str]:
        entry  = s.get('entry_price', 0)
        sl     = s.get('stop_loss',   0)
        tp     = s.get('take_profit', 0)

        if not (entry > 0 and sl > 0 and tp > 0):
            return True, "", "rr_filter"   # بيانات غير كاملة — تجاوز (الفلتر 1 يمسك هذا)

        risk   = abs(entry - sl)
        reward = abs(tp - entry)

        if risk == 0:
            return False, "SL == Entry — مخاطرة صفرية مشبوهة", "rr_filter"

        rr = reward / risk
        if rr < MIN_RISK_REWARD:
            return (
                False,
                f"نسبة المخاطرة/الربح ضعيفة | RR={rr:.2f} (الحد الأدنى={MIN_RISK_REWARD}) "
                f"— المكسب المحتمل {reward:.2f} أقل من الخسارة المحتملة {risk:.2f}",
                "rr_filter"
            )

        return True, "", "rr_filter"

    # ── الفلتر 6: رصيد الحساب ────────────────────────────────────

    def _f6_balance(self, s: dict) -> Tuple[bool, str, str]:
        if self.balance_manager is None:
            return True, "", "balance_filter"

        try:
            can = self.balance_manager.can_trade()
        except Exception:
            return True, "", "balance_filter"

        if not can:
            state = self.balance_manager.get_state()
            bal   = f"${state.balance:,.2f}" if state else "؟"
            return (
                False,
                f"الرصيد غير كافٍ أو الحساب غير صحي | الرصيد={bal}",
                "balance_filter"
            )

        return True, "", "balance_filter"

    # ── الفلتر 7: SmartFilterEngine ──────────────────────────────

    def _f7_smart_filter(self, s: dict) -> Tuple[bool, str, str]:
        """
        Asset-specific smart filter — routes to metal/crypto/equity logic
        based on the signal symbol. Fails open when external providers are
        unavailable.
        """
        result = self._smart_filter.evaluate(
            signal=s,
            market_context=self._market_data,
            news_context=self.news_feed,
        )

        if not result.passed:
            return (
                False,
                result.reason,
                result.filter_name,
            )

        return True, "", result.filter_name

    # ── إرسال تقرير الرفض ────────────────────────────────────────

    async def _send_rejection_report(self, signal: dict, reason: str, fname: str):
        """يُرسِل تقرير رفض مفصَّل للمالك عبر قناة التقارير."""
        if self.channel_reporter:
            try:
                await self.channel_reporter.report_trade_rejected(
                    signal=signal,
                    reason=reason,
                    filter_name=fname,
                )
            except Exception as e:
                logger.error(f"Rejection report send failed: {e}")
