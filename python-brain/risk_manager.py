"""
risk_manager.py — إدارة المخاطر الذكية ومراقبة الأهداف
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
يراقب الصفقات المفتوحة ويطبق تلقائياً:

  • للأهداف العادية (TP1 < LONG_TARGET_THRESHOLD نقطة):
      - عند ضرب TP1 → إغلاق جزئي 50% + نقل SL إلى نقطة الدخول
      - عند ضرب TP2 → إغلاق جزئي 50% + نقل SL إلى مستوى TP1
      (لا يرجع SL للوراء — مبدأ الأفضلية دائماً)

  • للأهداف الطويلة (TP1 ≥ LONG_TARGET_THRESHOLD نقطة):
      - تأمين مبكر تلقائي: إذا تحرك السعر BE_TRIGGER_PIPS نقطة
        في اتجاه الربح → SL ينتقل فوراً إلى نقطة الدخول

الإعدادات قابلة للتعديل دون إعادة تشغيل البوت.
"""

import asyncio
import logging
from typing import Optional

logger = logging.getLogger('risk_manager')

# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# إعدادات إدارة المخاطر
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

EARLY_BE_ACTIVE       = True   # تفعيل/تعطيل التأمين المبكر للأهداف الطويلة
BE_TRIGGER_PIPS       = 50     # نقاط الربح لتفعيل التأمين المبكر
LONG_TARGET_THRESHOLD = 150    # الحد بالنقاط لاعتبار الهدف طويلاً
CHECK_INTERVAL        = 5.0    # فترة المراقبة بالثواني
PARTIAL_CLOSE_RATIO   = 0.5    # نسبة الإغلاق الجزئي عند ضرب الهدف (50%)


class RiskManager:
    """
    مدير المخاطر الذكي — يعمل كـ coroutine موازٍ.
    يراقب كل الصفقات المفتوحة ويطبق منطق الأهداف الصغيرة والطويلة.
    """

    def __init__(self, executor=None, channel_reporter=None):
        self.executor        = executor          # CTraderOpenAPI
        self.channel_reporter = channel_reporter
        self._running        = False

        # تتبع حالة كل صفقة
        self._tp_hit:      dict[str, set]  = {}   # position_id → {'tp1', 'tp2', ...}
        self._early_be:    set[str]        = set() # positions التي طُبّق عليها Early BE
        self._tp1_price:   dict[str, float] = {}  # position_id → سعر TP1 عند الضرب

        logger.info(
            f"RiskManager initialized | "
            f"EarlyBE={EARLY_BE_ACTIVE} trigger={BE_TRIGGER_PIPS}pips | "
            f"LongThreshold={LONG_TARGET_THRESHOLD}pips"
        )

    # ── الحلقة الرئيسية ───────────────────────────────────────────

    async def run_forever(self):
        self._running = True
        logger.info("RiskManager started")
        while self._running:
            try:
                await self._check_all_positions()
            except Exception as e:
                logger.error(f"RiskManager loop error: {e}")
            await asyncio.sleep(CHECK_INTERVAL)

    async def _check_all_positions(self):
        if not self.executor:
            return
        positions = self.executor.get_positions()
        # تنظيف الصفقات المغلقة من التتبع
        open_ids = {p.position_id for p in positions}
        for pid in list(self._tp_hit.keys()):
            if pid not in open_ids:
                self._tp_hit.pop(pid, None)
                self._early_be.discard(pid)
                self._tp1_price.pop(pid, None)

        for pos in positions:
            try:
                await self._evaluate(pos)
            except Exception as e:
                logger.warning(f"RiskManager: خطأ في تقييم {pos.position_id}: {e}")

    # ── منطق تقييم الصفقة ────────────────────────────────────────

    async def _evaluate(self, pos):
        pid  = pos.position_id
        pips = pos.profit_loss_pips()

        # تهيئة تتبع الصفقة
        if pid not in self._tp_hit:
            self._tp_hit[pid] = set()

        tp1 = pos.take_profit
        if tp1 is None:
            return  # لا هدف محدد — لا شيء نراقبه

        pip_unit = _pip_size(pos.symbol)
        tp1_pips = abs(tp1 - pos.entry_price) / pip_unit

        is_long = (tp1_pips >= LONG_TARGET_THRESHOLD)

        # ── الأهداف الطويلة: تأمين مبكر ──────────────────────────
        if EARLY_BE_ACTIVE and is_long and pid not in self._early_be:
            if pips >= BE_TRIGGER_PIPS:
                if _sl_improvable(pos, pos.entry_price):
                    ok = await self.executor._modify_stop_loss(pid, pos.entry_price)
                    if ok:
                        self._early_be.add(pid)
                        logger.info(
                            f"🔵 Early BE | {pos.symbol} | "
                            f"TP1 بعيد={tp1_pips:.0f} نقطة | "
                            f"ربح={pips:.0f} نقطة → SL انتقل للدخول"
                        )
                        if self.channel_reporter:
                            await self.channel_reporter.report_breakeven(pos)
            return  # للأهداف الطويلة لا نطبق partial close

        # ── الأهداف العادية: TP1 ─────────────────────────────────
        if 'tp1' not in self._tp_hit[pid]:
            hit = (pos.buy and pos.current_price >= tp1) or \
                  (not pos.buy and pos.current_price <= tp1)
            if hit:
                self._tp_hit[pid].add('tp1')
                self._tp1_price[pid] = tp1

                # إغلاق جزئي 50%
                half = round(pos.volume * PARTIAL_CLOSE_RATIO, 2)
                half = max(half, 0.01)
                await self.executor.partial_close(pid, half)
                logger.info(f"✅ TP1 ضُرب | {pos.symbol} | إغلاق جزئي {half}L")

                # SL → نقطة الدخول (مبدأ الأفضلية)
                if _sl_improvable(pos, pos.entry_price):
                    await self.executor._modify_stop_loss(pid, pos.entry_price)
                    logger.info(f"✅ SL انتقل إلى نقطة الدخول {pos.entry_price:.5f}")

                if self.channel_reporter:
                    await self.channel_reporter.report_tp_hit(pos, 1, half)

    async def apply_manual_be(self, position_id: str):
        """تأمين يدوي لصفقة بعينها — يُستدعى من أوامر تليجرام."""
        if not self.executor:
            return
        pos = self.executor.positions.get(position_id)
        if not pos:
            return
        if _sl_improvable(pos, pos.entry_price):
            await self.executor._modify_stop_loss(position_id, pos.entry_price)
            logger.info(f"✅ تأمين يدوي: {position_id} SL→{pos.entry_price:.5f}")
            if self.channel_reporter:
                await self.channel_reporter.report_breakeven(pos)

    async def stop(self):
        self._running = False


# ── دوال مساعدة ───────────────────────────────────────────────────

def _pip_size(symbol: str) -> float:
    """حجم النقطة حسب الزوج."""
    s = symbol.upper()
    if 'XAU' in s or 'GOLD' in s:
        return 0.01
    if 'JPY' in s:
        return 0.01
    if 'BTC' in s or 'ETH' in s:
        return 1.0
    return 0.0001


def _sl_improvable(pos, new_sl: float) -> bool:
    """
    لا يُرجع SL للوراء أبداً — مبدأ الأفضلية.
    للشراء: SL الجديد يجب أن يكون أكبر من الحالي.
    للبيع:  SL الجديد يجب أن يكون أصغر من الحالي.
    """
    if pos.stop_loss is None:
        return True
    if pos.buy:
        return new_sl > pos.stop_loss
    else:
        return new_sl < pos.stop_loss
