"""
control_bot.py — بوت التحكم عبر تليجرام
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
يُشغّل coroutine دوري لمراقبة الحالة وإرسال تقارير منتظمة.
أوامر التحكم اللحظية (إغلاق، إيقاف، تأمين) تُعالَج مباشرة
في telegram_listener._handle_message.

يتكامل مع:
  • BalanceManager  — حالة الرصيد
  • PauseManager    — وضع الإيقاف
  • CTraderOpenAPI  — عدد الصفقات المفتوحة
"""

import asyncio
import logging

logger = logging.getLogger('control_bot')

STATUS_INTERVAL = 300  # إرسال تقرير الحالة كل 5 دقائق (0 = معطّل)


class ControlBot:
    def __init__(
        self,
        balance_manager  = None,
        fix_executor     = None,
        news_feed        = None,
        market_feed      = None,
        channel_reporter = None,
    ):
        self.balance_manager  = balance_manager
        self.fix_executor     = fix_executor
        self.news_feed        = news_feed
        self.market_feed      = market_feed
        self.channel_reporter = channel_reporter
        self._running         = False
        logger.info("ControlBot initialized")

    async def run_forever(self):
        self._running = True
        logger.info("ControlBot started")

        while self._running:
            try:
                await asyncio.sleep(STATUS_INTERVAL if STATUS_INTERVAL > 0 else 3600)

                if STATUS_INTERVAL > 0:
                    await self._send_status()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"ControlBot error: {e}")
                await asyncio.sleep(30)

    async def _send_status(self):
        """إرسال تقرير الحالة الدوري إلى قناة التقارير."""
        try:
            from pause_manager import pause_manager

            state = (self.balance_manager.get_state()
                     if self.balance_manager else None)
            positions = (self.fix_executor.get_positions()
                         if self.fix_executor else [])

            pause_status = pause_manager.status()
            balance_str  = f"${state.balance:,.2f}" if state else "—"
            equity_str   = f"${state.equity:,.2f}"  if state else "—"

            status_msg = (
                f"📊 **تقرير دوري**\n"
                f"الرصيد:  `{balance_str}`\n"
                f"الأسهم: `{equity_str}`\n"
                f"صفقات مفتوحة: `{len(positions)}`\n"
                f"الحالة: {pause_status}"
            )

            if self.channel_reporter:
                await self.channel_reporter._send(status_msg)

        except Exception as e:
            logger.warning(f"ControlBot status send error: {e}")

    async def stop(self):
        self._running = False
