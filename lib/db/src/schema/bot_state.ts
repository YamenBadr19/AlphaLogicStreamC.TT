import { pgTable, text, boolean, real, timestamp, integer } from "drizzle-orm/pg-core";
import { createInsertSchema } from "drizzle-zod";
import { z } from "zod/v4";

export const botStateTable = pgTable("bot_state", {
  id: text("id").primaryKey().default("singleton"),
  running: boolean("running").notNull().default(false),
  mode: text("mode").notNull().default("demo"), // demo or live
  version: text("version").notNull().default("5.0.0"),
  connectedTelegram: boolean("connected_telegram").notNull().default(false),
  connectedCtrader: boolean("connected_ctrader").notNull().default(false),
  newsModeActive: boolean("news_mode_active").notNull().default(false),
  newsModeReason: text("news_mode_reason"),
  newsModeUntil: timestamp("news_mode_until", { withTimezone: true }),
  balance: real("balance").notNull().default(0),
  equity: real("equity").notNull().default(0),
  freeMargin: real("free_margin").notNull().default(0),
  usedMargin: real("used_margin").notNull().default(0),
  usedMarginPercent: real("used_margin_percent").notNull().default(0),
  dailyPnl: real("daily_pnl").notNull().default(0),
  startedAt: timestamp("started_at", { withTimezone: true }),
  lastHeartbeatAt: timestamp("last_heartbeat_at", { withTimezone: true }),
  lastSignalAt: timestamp("last_signal_at", { withTimezone: true }),
  currentGoldPrice: real("current_gold_price"),
  goldChangePct: real("gold_change_pct"),
  goldRsi: real("gold_rsi"),
  goldAtr: real("gold_atr"),
  goldEma50: real("gold_ema50"),
  goldPivotR1: real("gold_pivot_r1"),
  goldPivotS1: real("gold_pivot_s1"),
  goldTrend: text("gold_trend").default("neutral"),
  openPositionsCount: integer("open_positions_count").notNull().default(0),
  updatedAt: timestamp("updated_at", { withTimezone: true }).notNull().defaultNow(),
});

export const insertBotStateSchema = createInsertSchema(botStateTable).omit({ updatedAt: true });
export type InsertBotState = z.infer<typeof insertBotStateSchema>;
export type BotState = typeof botStateTable.$inferSelect;
