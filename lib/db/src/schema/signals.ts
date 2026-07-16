import { pgTable, text, integer, real, timestamp, pgEnum } from "drizzle-orm/pg-core";
import { createInsertSchema } from "drizzle-zod";
import { z } from "zod/v4";

export const signalStatusEnum = pgEnum("signal_status", ["pending", "validated", "rejected", "executed"]);

export const signalsTable = pgTable("signals", {
  id: text("id").primaryKey(),
  symbol: text("symbol").notNull(),
  side: text("side").notNull(), // BUY or SELL
  entryPrice: real("entry_price").notNull(),
  stopLoss: real("stop_loss"),
  takeProfit: real("take_profit"),
  status: signalStatusEnum("status").notNull().default("pending"),
  rejectionReason: text("rejection_reason"),
  confluenceLevel: integer("confluence_level"),
  sourceChannel: text("source_channel"),
  rawMessage: text("raw_message"),
  formatType: text("format_type"), // formal, american, arabic, mixed
  positionId: text("position_id"),
  receivedAt: timestamp("received_at", { withTimezone: true }).notNull().defaultNow(),
  executedAt: timestamp("executed_at", { withTimezone: true }),
});

export const insertSignalSchema = createInsertSchema(signalsTable).omit({ receivedAt: true });
export type InsertSignal = z.infer<typeof insertSignalSchema>;
export type Signal = typeof signalsTable.$inferSelect;
