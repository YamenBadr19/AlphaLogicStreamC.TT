import { pgTable, text, real, boolean, integer, timestamp } from "drizzle-orm/pg-core";
import { createInsertSchema } from "drizzle-zod";
import { z } from "zod/v4";

export const positionsTable = pgTable("positions", {
  positionId: text("position_id").primaryKey(),
  symbol: text("symbol").notNull(),
  side: text("side").notNull(), // BUY or SELL
  volume: real("volume").notNull(),
  entryPrice: real("entry_price").notNull(),
  currentPrice: real("current_price").notNull().default(0),
  stopLoss: real("stop_loss"),
  takeProfit: real("take_profit"),
  unrealizedPnl: real("unrealized_pnl").notNull().default(0),
  unrealizedPnlPips: real("unrealized_pnl_pips").notNull().default(0),
  trailingStopActive: boolean("trailing_stop_active").notNull().default(false),
  breakevenMoved: boolean("breakeven_moved").notNull().default(false),
  confluenceLevel: integer("confluence_level"),
  signalSource: text("signal_source"),
  openedAt: timestamp("opened_at", { withTimezone: true }).notNull().defaultNow(),
  closedAt: timestamp("closed_at", { withTimezone: true }),
  closedPrice: real("closed_price"),
  realizedPnl: real("realized_pnl"),
  isOpen: boolean("is_open").notNull().default(true),
});

export const insertPositionSchema = createInsertSchema(positionsTable).omit({ openedAt: true });
export type InsertPosition = z.infer<typeof insertPositionSchema>;
export type Position = typeof positionsTable.$inferSelect;
