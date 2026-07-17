"""
pause_manager.py — وضع الأمان والتعليق المؤقت
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
يدير إيقاف البوت مؤقتاً أو بشكل دائم (حتى إشعار آخر) مع:
  • أزرار Inline لإغلاق الصفقات أو إبقائها عند الإيقاف
  • زر 🟢 إعادة التشغيل الفوري
  • دعم مدة محددة: /pause 2h, /pause 30m, /pause 1d
  • دعم إيقاف بلا نهاية: /pause infinite أو 'ايقاف حتى اشعار اخر'
"""

import asyncio
import logging
import re
from datetime import datetime, timezone, timedelta
from typing import Optional, TYPE_CHECKING

logger = logging.getLogger('pause_manager')

# قيم إشارة الإيقاف الدائم
INFINITE_SIGNALS = {
    'infinite', 'inf', '∞',
    'ايقاف حتى اشعار اخر',
    'إيقاف حتى إشعار آخر',
    'حتى اشعار اخر',
    'حتى إشعار آخر',
}

# الأزرار الـ Inline
BTN_CLOSE_ALL   = "pause_close_all"
BTN_KEEP_OPEN   = "pause_keep_open"
BTN_RESUME      = "pause_resume"


class PauseManager:
    """
    مدير وضع الإيقاف.
    يُستخدم كـ singleton عبر الاستيراد: from pause_manager import pause_manager
    """

    def __init__(self):
        self._paused_until: Optional[datetime] = None
        self._is_infinite  = False
        self._executor     = None   # يُعيَّن من main.py
        self._client       = None   # Telethon client
        self._notify_chat  = None   # chat_id لإرسال أزرار التأكيد
        logger.info("PauseManager initialized")

    def set_dependencies(self, executor, client=None, notify_chat: int = None):
        """يُستدعى من main.py بعد تهيئة كل المكوّنات."""
        self._executor    = executor
        self._client      = client
        self._notify_chat = notify_chat

    # ── واجهة الحالة ──────────────────────────────────────────────

    def is_paused(self) -> bool:
        """هل البوت موقوف الآن؟"""
        if self._paused_until is None:
            return False
        if self._is_infinite:
            return True
        return datetime.now(timezone.utc) < self._paused_until

    def status(self) -> str:
        if not self.is_paused():
            return "🟢 البوت يعمل بشكل طبيعي"
        if self._is_infinite:
            return "🔴 البوت موقوف حتى إشعار آخر"
        remaining = self._paused_until - datetime.now(timezone.utc)
        total_sec = int(remaining.total_seconds())
        h, rem = divmod(total_sec, 3600)
        m = rem // 60
        return f"⏸️ البوت موقوف | يعود بعد {h}س {m}د"

    # ── أوامر الإيقاف ─────────────────────────────────────────────

    async def pause(self, duration_str: str, chat_id: int = None) -> str:
        """
        إيقاف مؤقت أو دائم.
        duration_str أمثلة: '2h', '30m', '1d', 'infinite', 'ايقاف حتى اشعار اخر'
        """
        d = duration_str.strip().lower()

        if d in INFINITE_SIGNALS:
            msg = await self._do_pause_infinite(chat_id)
        else:
            msg = await self._do_pause_timed(d, chat_id)

        return msg

    async def _do_pause_timed(self, duration_str: str, chat_id: int = None) -> str:
        match = re.match(r'^(\d+)\s*([hmds])$', duration_str)
        if not match:
            return (
                f"❓ صيغة غير مدعومة: '{duration_str}'\n"
                f"أمثلة: /pause 2h | /pause 30m | /pause 1d | /pause infinite"
            )
        value, unit = int(match.group(1)), match.group(2)
        delta = {'h': timedelta(hours=value), 'm': timedelta(minutes=value),
                 'd': timedelta(days=value),  's': timedelta(seconds=value)}[unit]

        self._paused_until = datetime.now(timezone.utc) + delta
        self._is_infinite  = False
        until_str = self._paused_until.strftime('%H:%M UTC')
        label = f"⏸️ البوت موقوف حتى {until_str}"
        logger.info(f"⏸️ Paused for {duration_str} until {until_str}")

        await self._send_pause_confirmation(label, chat_id)
        return label

    async def _do_pause_infinite(self, chat_id: int = None) -> str:
        self._paused_until = datetime.max.replace(tzinfo=timezone.utc)
        self._is_infinite  = True
        label = "🔴 البوت موقوف حتى إشعار آخر"
        logger.info("🔴 Bot paused INDEFINITELY")
        await self._send_pause_confirmation(label, chat_id)
        return label

    async def resume(self) -> str:
        """إعادة التشغيل الفوري."""
        self._paused_until = None
        self._is_infinite  = False
        logger.info("🟢 Bot resumed")
        return "🟢 البوت يعمل الآن — تم استئناف التداول"

    # ── إرسال رسالة التأكيد مع الأزرار ──────────────────────────

    async def _send_pause_confirmation(self, label: str, chat_id: int = None):
        """يُرسل رسالة تأكيد مع أزرار Inline للتحكم في الصفقات المفتوحة."""
        client    = self._client
        target    = chat_id or self._notify_chat
        executor  = self._executor

        if not client or not target:
            return

        try:
            from telethon import Button

            # تحقق من الصفقات المفتوحة
            open_positions = executor.get_positions() if executor else []
            n = len(open_positions)

            if n > 0:
                # رسالة تفاعلية مع خيارين
                text = (
                    f"{label}\n\n"
                    f"📊 توجد {n} صفقة/صفقات مفتوحة حالياً.\n"
                    f"كيف ترغب في التعامل معها؟"
                )
                buttons = [
                    [Button.inline("❌ إغلاق جميع الصفقات المفتوحة", BTN_CLOSE_ALL)],
                    [Button.inline("🔓 ترك الصفقات الحالية مفتوحة", BTN_KEEP_OPEN)],
                    [Button.inline("🟢 إلغاء الإيقاف والعودة للتشغيل فوراً", BTN_RESUME)],
                ]
            else:
                # لا صفقات مفتوحة — فقط زر إعادة التشغيل
                text = f"{label}\n\n✅ لا توجد صفقات مفتوحة."
                buttons = [
                    [Button.inline("🟢 إلغاء الإيقاف والعودة للتشغيل فوراً", BTN_RESUME)],
                ]

            await client.send_message(target, text, buttons=buttons)

        except Exception as e:
            logger.error(f"PauseManager: خطأ في إرسال رسالة التأكيد: {e}")

    async def handle_callback(self, event, executor=None):
        """
        معالج أحداث الأزرار الـ Inline.
        يُسجَّل من telegram_listener بعد الاتصال.
        """
        data = event.data.decode('utf-8') if isinstance(event.data, bytes) else event.data
        ex   = executor or self._executor

        if data == BTN_RESUME:
            msg = await self.resume()
            await event.answer(msg)
            await event.edit(msg)

        elif data == BTN_CLOSE_ALL:
            if ex:
                n = await ex.close_all()
                msg = f"✅ تم إغلاق {n} صفقة | {self.status()}"
            else:
                msg = "❌ المنفّذ غير متاح"
            await event.answer(msg)
            await event.edit(msg)

        elif data == BTN_KEEP_OPEN:
            msg = f"🔓 الصفقات تعمل على أهدافها | {self.status()}"
            await event.answer(msg)
            await event.edit(msg)


# ── Singleton ─────────────────────────────────────────────────────
pause_manager = PauseManager()
