"""
control_bot.py — Telegram ControlBot (Bot API)
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
Listens for admin commands via Telegram Bot API (not userbot).
Commands are protected by CONTROL_BOT_CHAT_ID whitelist.

Commands:
  /status    — System health: executor, news mode, balance, uptime
  /balance   — Account equity + free margin
  /positions — List open positions
  /news      — Current economic calendar status
  /pause     — Pause auto-trading for 1h
  /resume    — Resume auto-trading
  /stats     — Execution statistics

Setup:
  1. @BotFather → /newbot → copy token
  2. Set TELEGRAM_BOT_TOKEN in Replit Secrets
  3. Set CONTROL_BOT_CHAT_ID to your Telegram user ID
"""

import asyncio
import logging
import os
import time
from datetime import datetime, timezone

logger = logging.getLogger('control_bot')

TELEGRAM_BOT_TOKEN  = os.environ.get("TELEGRAM_BOT_TOKEN",   "") or os.environ.get("CONTROL_BOT_TOKEN", "")
CONTROL_CHAT_ID     = os.environ.get("CONTROL_BOT_CHAT_ID",  "") or os.environ.get("CONTROL_CHAT_ID", "")
TRADING_SYMBOL      = os.environ.get("TRADING_SYMBOL", "XAUUSD")
BOT_ENABLED         = bool(TELEGRAM_BOT_TOKEN)


class ControlBot:
    def __init__(self, balance_manager, fix_executor, news_feed, market_feed):
        self._balance   = balance_manager
        self._executor  = fix_executor
        self._news_feed = news_feed
        self._market    = market_feed
        self._paused    = False
        self._pause_until = 0.0
        self._start_time  = time.monotonic()
        if BOT_ENABLED:
            logger.info("ControlBot enabled via python-telegram-bot")
        else:
            logger.warning("TELEGRAM_BOT_TOKEN not set — ControlBot disabled")

    def is_paused(self) -> bool:
        if self._pause_until and time.monotonic() < self._pause_until:
            return True
        self._paused = False
        return False

    def pause(self, duration_secs: float = 3600.0):
        self._paused     = True
        self._pause_until = time.monotonic() + duration_secs
        logger.warning(f"ControlBot: auto-trading PAUSED for {duration_secs/60:.0f} minutes")

    def resume(self):
        self._paused     = False
        self._pause_until = 0.0
        logger.info("ControlBot: auto-trading RESUMED")

    def _uptime_str(self) -> str:
        secs    = int(time.monotonic() - self._start_time)
        hours   = secs // 3600
        minutes = (secs % 3600) // 60
        secs    = secs % 60
        return f"{hours}h {minutes}m {secs}s"

    async def _handle_status(self) -> str:
        stats  = self._executor.stats() if hasattr(self._executor, 'stats') else {}
        b      = self._balance.status()
        news   = self._news_feed.status if hasattr(self._news_feed, 'status') else None
        price  = self._market.snapshot.current_price if hasattr(self._market, 'snapshot') else 0
        rsi    = self._market.snapshot.rsi_14 if hasattr(self._market, 'snapshot') else 0
        mode   = stats.get("mode", os.environ.get("CTRADER_MODE", "demo")).upper()
        dry_run = stats.get("dry_run", os.environ.get("DRY_RUN", "false").lower() == "true")
        live_allowed = stats.get(
            "allow_live_trading",
            os.environ.get("ALLOW_LIVE_TRADING", "false").lower() == "true",
        )
        news_s = f"🔴 ON — {news.reason[:40]}" if (news and news.active) else "🟢 OFF"
        conn   = "🟢 Connected" if stats.get("mcp_connected") else "🔴 Disconnected"

        return (
            f"📊 **Gold Blueprint v4.0.0**\n"
            f"━━━━━━━━━━━━━━━━━━━━━━━━━━━━\n"
            f"🤖 Executor:  {conn} ({mode})\n"
            f"🛡 Live Allowed: {'YES' if live_allowed else 'NO'}\n"
            f"🧪 Dry Run:   {'ON' if dry_run else 'OFF'}\n"
            f"💰 Equity:    ${b['equity']:,.2f} (Free: ${b['free_margin']:,.2f})\n"
            f"📈 {TRADING_SYMBOL}:   ${price:,.2f}  RSI: {rsi:.1f}\n"
            f"📰 News Mode: {news_s}\n"
            f"⏸ Paused:    {'Yes' if self.is_paused() else 'No'}\n"
            f"⏱ Uptime:    {self._uptime_str()}\n"
            f"✅ Executed:  {stats.get('executed', 0)}\n"
            f"❌ Rejected:  {stats.get('rejected', 0)}\n"
            f"📦 Positions: {stats.get('open_positions', 0)}"
        )

    async def _handle_positions(self) -> str:
        try:
            positions = await self._executor.get_positions()
            if not positions:
                return "📭 No open positions"
            lines = ["📦 **Open Positions**\n━━━━━━━━━━━━━━━━━━━"]
            for p in positions[:10]:
                lines.append(
                    f"ID: `{p.get('positionId','?')}`  "
                    f"{p.get('tradeType','?')} {p.get('volume','?')}L  "
                    f"Entry: {p.get('entryPrice','?'):.2f}  "
                    f"SL: {p.get('stopLoss','?')}"
                )
            return "\n".join(lines)
        except Exception as e:
            return f"❌ Error fetching positions: {e}"

    async def run_forever(self):
        if not BOT_ENABLED:
            logger.info("ControlBot disabled (no TELEGRAM_BOT_TOKEN) — sleeping")
            while True:
                await asyncio.sleep(3600)

        try:
            from telegram.ext import (
                Application, CommandHandler, ContextTypes,
            )
            from telegram import Update

            async def guard(update: Update) -> bool:
                if not CONTROL_CHAT_ID:
                    return True
                cid = str(update.effective_chat.id) if update.effective_chat else ""
                if cid != CONTROL_CHAT_ID.strip():
                    await update.message.reply_text("⛔️ Unauthorized")
                    logger.warning(f"Unauthorized ControlBot access from {cid}")
                    return False
                return True

            async def cmd_status(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                if not await guard(update):
                    return
                msg = await self._handle_status()
                await update.message.reply_text(msg, parse_mode="Markdown")

            async def cmd_balance(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                if not await guard(update):
                    return
                b = self._balance.status()
                await update.message.reply_text(
                    f"💰 Equity: ${b['equity']:,.2f}\n"
                    f"📊 Free Margin: ${b['free_margin']:,.2f}\n"
                    f"📡 Source: {b['source']}\n"
                    f"⚠️ Risk/trade: {b['risk_pct']}%  Max lot: {b['max_lot']}"
                )

            async def cmd_positions(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                if not await guard(update):
                    return
                msg = await self._handle_positions()
                await update.message.reply_text(msg, parse_mode="Markdown")

            async def cmd_news(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                if not await guard(update):
                    return
                news = self._news_feed.status if hasattr(self._news_feed, 'status') else None
                if news and news.active:
                    await update.message.reply_text(
                        f"📰 NEWS MODE ACTIVE\n"
                        f"Event: {news.triggering_event}\n"
                        f"Reason: {news.reason}\n"
                        f"Expires in: {news.minutes_remaining():.1f} min"
                    )
                else:
                    await update.message.reply_text("📰 No high-impact events active — trading normal")

            async def cmd_pause(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                if not await guard(update):
                    return
                self.pause(3600.0)
                await update.message.reply_text("⏸ Auto-trading paused for 1 hour.\n/resume to cancel.")

            async def cmd_resume(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                if not await guard(update):
                    return
                self.resume()
                await update.message.reply_text("▶️ Auto-trading resumed.")

            async def cmd_stats(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                if not await guard(update):
                    return
                stats = self._executor.stats() if hasattr(self._executor, 'stats') else {}
                await update.message.reply_text(
                    f"📊 Session Stats\n"
                    f"━━━━━━━━━━━━━━━━\n"
                    f"✅ Executed:  {stats.get('executed', 0)}\n"
                    f"❌ Rejected:  {stats.get('rejected', 0)}\n"
                    f"📦 Positions: {stats.get('open_positions', 0)}\n"
                    f"⏱ Uptime:    {self._uptime_str()}"
                )

            app = (
                Application.builder()
                .token(TELEGRAM_BOT_TOKEN)
                .build()
            )
            # ─── Manual Trade Entry ───────────────────────────────────────
            async def cmd_buy(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                """
                /buy PRICE SL TP [LOT]
                مثال: /buy 2350.00 2335.00 2370.00
                """
                if not await guard(update):
                    return
                args = ctx.args or []
                if len(args) < 3:
                    await update.message.reply_text(
                        "⚠️ الاستخدام: `/buy PRICE SL TP [LOT]`\n"
                        "مثال: `/buy 2350.00 2335.00 2370.00`",
                        parse_mode="Markdown",
                    )
                    return
                try:
                    entry = float(args[0])
                    sl    = float(args[1])
                    tp    = float(args[2])
                    lot   = float(args[3]) if len(args) >= 4 else None
                except ValueError:
                    await update.message.reply_text("❌ أرقام غير صحيحة. مثال: `/buy 2350.00 2335.00 2370.00`", parse_mode="Markdown")
                    return

                await update.message.reply_text(
                    f"📥 جاري تنفيذ أمر BUY…\n"
                    f"Entry: {entry} | SL: {sl} | TP: {tp}"
                    + (f" | Lot: {lot}" if lot else ""),
                )
                try:
                    signal_dict = {
                        "symbol":      TRADING_SYMBOL,
                        "signal_type": "BUY",
                        "entry_price": entry,
                        "stop_loss":   sl,
                        "take_profit": tp,
                        "lot_size":    lot,
                        "source":      "MANUAL_BOT",
                    }
                    result = await self._executor.execute_signal(signal_dict)
                    if result and result.get("success"):
                        await update.message.reply_text(
                            f"✅ BUY تم التنفيذ\n"
                            f"Position ID: `{result.get('position_id', '?')}`\n"
                            f"Entry: {entry} | SL: {sl} | TP: {tp}",
                            parse_mode="Markdown",
                        )
                    else:
                        err = result.get("error", "خطأ غير معروف") if result else "لم يُعد البوت نتيجة"
                        await update.message.reply_text(f"❌ فشل التنفيذ: {err}")
                except Exception as e:
                    await update.message.reply_text(f"❌ استثناء أثناء التنفيذ: {e}")

            async def cmd_sell(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                """
                /sell PRICE SL TP [LOT]
                مثال: /sell 2350.00 2365.00 2330.00
                """
                if not await guard(update):
                    return
                args = ctx.args or []
                if len(args) < 3:
                    await update.message.reply_text(
                        "⚠️ الاستخدام: `/sell PRICE SL TP [LOT]`\n"
                        "مثال: `/sell 2350.00 2365.00 2330.00`",
                        parse_mode="Markdown",
                    )
                    return
                try:
                    entry = float(args[0])
                    sl    = float(args[1])
                    tp    = float(args[2])
                    lot   = float(args[3]) if len(args) >= 4 else None
                except ValueError:
                    await update.message.reply_text("❌ أرقام غير صحيحة.", parse_mode="Markdown")
                    return

                await update.message.reply_text(
                    f"📥 جاري تنفيذ أمر SELL…\n"
                    f"Entry: {entry} | SL: {sl} | TP: {tp}"
                    + (f" | Lot: {lot}" if lot else ""),
                )
                try:
                    signal_dict = {
                        "symbol":      TRADING_SYMBOL,
                        "signal_type": "SELL",
                        "entry_price": entry,
                        "stop_loss":   sl,
                        "take_profit": tp,
                        "lot_size":    lot,
                        "source":      "MANUAL_BOT",
                    }
                    result = await self._executor.execute_signal(signal_dict)
                    if result and result.get("success"):
                        await update.message.reply_text(
                            f"✅ SELL تم التنفيذ\n"
                            f"Position ID: `{result.get('position_id', '?')}`\n"
                            f"Entry: {entry} | SL: {sl} | TP: {tp}",
                            parse_mode="Markdown",
                        )
                    else:
                        err = result.get("error", "خطأ غير معروف") if result else "لم يُعد البوت نتيجة"
                        await update.message.reply_text(f"❌ فشل التنفيذ: {err}")
                except Exception as e:
                    await update.message.reply_text(f"❌ استثناء أثناء التنفيذ: {e}")

            async def cmd_close(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                """/close POSITION_ID — إغلاق مركز محدد"""
                if not await guard(update):
                    return
                args = ctx.args or []
                if not args:
                    await update.message.reply_text(
                        "⚠️ الاستخدام: `/close POSITION_ID`\n"
                        "استخدم /positions لرؤية المعرفات",
                        parse_mode="Markdown",
                    )
                    return
                pos_id = args[0]
                await update.message.reply_text(f"🔄 جاري إغلاق المركز `{pos_id}`…", parse_mode="Markdown")
                try:
                    if hasattr(self._executor, "close_position"):
                        result = await self._executor.close_position(int(pos_id))
                        if result:
                            await update.message.reply_text(f"✅ تم إغلاق المركز `{pos_id}`", parse_mode="Markdown")
                        else:
                            await update.message.reply_text(f"❌ فشل إغلاق المركز `{pos_id}`", parse_mode="Markdown")
                    else:
                        await update.message.reply_text("❌ المنفذ الحالي لا يدعم إغلاق المراكز يدوياً")
                except Exception as e:
                    await update.message.reply_text(f"❌ خطأ: {e}")

            async def cmd_closeall(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                """/closeall — إغلاق جميع المراكز المفتوحة"""
                if not await guard(update):
                    return
                await update.message.reply_text("🔄 جاري إغلاق جميع المراكز…")
                try:
                    positions = await self._executor.get_positions()
                    if not positions:
                        await update.message.reply_text("📭 لا توجد مراكز مفتوحة")
                        return
                    closed = 0
                    failed = 0
                    for p in positions:
                        pid = p.get("positionId")
                        if pid and hasattr(self._executor, "close_position"):
                            ok = await self._executor.close_position(
                                int(pid),
                                symbol=p.get("symbol"),
                                volume=int(p.get("volumeUnits", 0)),
                            )
                            if ok:
                                closed += 1
                            else:
                                failed += 1
                    await update.message.reply_text(
                        f"✅ تم إغلاق {closed} مركز"
                        + (f"\n❌ فشل {failed} مركز" if failed else "")
                    )
                except Exception as e:
                    await update.message.reply_text(f"❌ خطأ: {e}")

            async def cmd_closechannel(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                """/closechannel CHANNEL_ID — إغلاق صفقات قناة معينة فقط"""
                if not await guard(update):
                    return
                args = ctx.args or []
                if not args:
                    await update.message.reply_text(
                        "⚠️ الاستخدام: `/closechannel CHANNEL_ID`\n"
                        "يتم إغلاق جميع صفقات القناة المحددة فقط دون التأثير على باقي القنوات.",
                        parse_mode="Markdown",
                    )
                    return
                channel_id = args[0]
                await update.message.reply_text(
                    f"🔄 جاري إغلاق صفقات القناة `{channel_id}` فقط…",
                    parse_mode="Markdown",
                )
                try:
                    if hasattr(self._executor, "close_positions_by_channel"):
                        closed, failed = await self._executor.close_positions_by_channel(channel_id)
                        await update.message.reply_text(
                            f"✅ تم إغلاق {closed} صفقة\n"
                            + (f"❌ فشل {failed} صفقة" if failed else "")
                        )
                    else:
                        await update.message.reply_text("❌ المنفذ الحالي لا يدعم الإغلاق المخصص للقناة")
                except Exception as e:
                    await update.message.reply_text(f"❌ خطأ: {e}")

            async def cmd_token(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
                """/token — حالة Access Token وانتهاء صلاحيته"""
                if not await guard(update):
                    return
                try:
                    if hasattr(self._executor, "_token") and self._executor._token:
                        t = self._executor._token
                        from datetime import datetime, timezone
                        now = datetime.now(timezone.utc)
                        access_secs  = (t.access_expires_at - now).total_seconds()
                        refresh_secs = (t.refresh_expires_at - now).total_seconds()
                        access_str   = (
                            f"{int(access_secs/3600)}h {int((access_secs%3600)/60)}m"
                            if access_secs > 0 else "❌ منتهي"
                        )
                        refresh_str  = (
                            f"{int(refresh_secs/86400)}d {int((refresh_secs%86400)/3600)}h"
                            if refresh_secs > 0 else "❌ منتهي"
                        )
                        await update.message.reply_text(
                            f"🔐 **حالة التوكن**\n"
                            f"━━━━━━━━━━━━━━━━━━\n"
                            f"Access Token:  `{access_str}`\n"
                            f"Refresh Token: `{refresh_str}`\n"
                            f"{'⚠️ سيتجدد قريباً تلقائياً' if 0 < access_secs < 3600 else ''}",
                            parse_mode="Markdown",
                        )
                    else:
                        token_val = os.environ.get("CTRADER_ACCESS_TOKEN", "")
                        status    = "✅ موجود" if token_val else "❌ غير موجود"
                        await update.message.reply_text(
                            f"🔐 CTRADER_ACCESS_TOKEN: {status}\n"
                            f"(لا توجد معلومات تفصيلية عن الانتهاء — استخدم Refresh Token)"
                        )
                except Exception as e:
                    await update.message.reply_text(f"❌ خطأ: {e}")

            # ─── Register all handlers ────────────────────────────────────
            app.add_handler(CommandHandler("status",    cmd_status))
            app.add_handler(CommandHandler("balance",   cmd_balance))
            app.add_handler(CommandHandler("positions", cmd_positions))
            app.add_handler(CommandHandler("news",      cmd_news))
            app.add_handler(CommandHandler("pause",     cmd_pause))
            app.add_handler(CommandHandler("resume",    cmd_resume))
            app.add_handler(CommandHandler("stats",     cmd_stats))
            app.add_handler(CommandHandler("buy",       cmd_buy))
            app.add_handler(CommandHandler("sell",      cmd_sell))
            app.add_handler(CommandHandler("close",       cmd_close))
            app.add_handler(CommandHandler("closeall",    cmd_closeall))
            app.add_handler(CommandHandler("closechannel", cmd_closechannel))
            app.add_handler(CommandHandler("token",       cmd_token))

            logger.info(
                "ControlBot running — commands: "
                "/status /balance /positions /news /pause /resume /stats "
                "/buy /sell /close /closeall /closechannel /token"
            )
            async with app:
                await app.start()
                await app.updater.start_polling(drop_pending_updates=True)
                while True:
                    await asyncio.sleep(60)

        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error(f"ControlBot error: {e}", exc_info=True)
            while True:
                await asyncio.sleep(3600)
