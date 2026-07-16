import { Router, type IRouter } from "express";
import { eq } from "drizzle-orm";
import { db, botStateTable } from "@workspace/db";
import {
  GetBalanceResponse,
  GetNewsStatusResponse,
  GetMarketDataResponse,
} from "@workspace/api-zod";

const router: IRouter = Router();

router.get("/balance", async (req, res): Promise<void> => {
  const [state] = await db.select().from(botStateTable).where(eq(botStateTable.id, "singleton"));

  if (!state) {
    res.json(GetBalanceResponse.parse({
      balance: 0,
      equity: 0,
      free_margin: 0,
      used_margin: 0,
      used_margin_percent: 0,
      can_trade: false,
      daily_pnl: 0,
      daily_pnl_percent: 0,
      updated_at: new Date().toISOString(),
    }));
    return;
  }

  const dailyPnlPct = state.balance > 0
    ? (state.dailyPnl / state.balance) * 100
    : 0;

  res.json(GetBalanceResponse.parse({
    balance: state.balance,
    equity: state.equity,
    free_margin: state.freeMargin,
    used_margin: state.usedMargin,
    used_margin_percent: state.usedMarginPercent,
    can_trade: state.running && state.balance >= 100 && state.usedMarginPercent < 80,
    daily_pnl: state.dailyPnl,
    daily_pnl_percent: dailyPnlPct,
    updated_at: state.updatedAt.toISOString(),
  }));
});

router.get("/news/status", async (req, res): Promise<void> => {
  const [state] = await db.select().from(botStateTable).where(eq(botStateTable.id, "singleton"));

  // Mock upcoming events (in production these come from the Python brain via DB)
  const now = new Date();
  const mockEvents = [
    {
      title: "FOMC Meeting Minutes",
      currency: "USD",
      impact: "high",
      scheduled_at: new Date(now.getTime() + 4 * 3600 * 1000).toISOString(),
      minutes_until: 240,
    },
    {
      title: "US CPI m/m",
      currency: "USD",
      impact: "high",
      scheduled_at: new Date(now.getTime() + 26 * 3600 * 1000).toISOString(),
      minutes_until: 1560,
    },
    {
      title: "Non-Farm Payrolls",
      currency: "USD",
      impact: "high",
      scheduled_at: new Date(now.getTime() + 50 * 3600 * 1000).toISOString(),
      minutes_until: 3000,
    },
  ];

  res.json(GetNewsStatusResponse.parse({
    news_mode_active: state?.newsModeActive ?? false,
    news_mode_reason: state?.newsModeReason ?? null,
    news_mode_until: state?.newsModeUntil?.toISOString() ?? null,
    upcoming_events: mockEvents,
    last_updated: state?.updatedAt.toISOString() ?? new Date().toISOString(),
  }));
});

router.get("/market/data", async (req, res): Promise<void> => {
  const [state] = await db.select().from(botStateTable).where(eq(botStateTable.id, "singleton"));

  const price = state?.currentGoldPrice ?? 3285.40;
  const prevClose = 3267.80;

  res.json(GetMarketDataResponse.parse({
    symbol: "XAUUSD",
    current_price: price,
    prev_close: prevClose,
    change_pct: state?.goldChangePct ?? ((price - prevClose) / prevClose) * 100,
    rsi_14: state?.goldRsi ?? 58.3,
    atr_14: state?.goldAtr ?? 18.5,
    ema_50: state?.goldEma50 ?? 3241.20,
    pivot_r1: state?.goldPivotR1 ?? 3310.50,
    pivot_s1: state?.goldPivotS1 ?? 3255.10,
    trend: (state?.goldTrend as "bullish" | "bearish" | "neutral") ?? "bullish",
    updated_at: state?.updatedAt.toISOString() ?? new Date().toISOString(),
  }));
});

export default router;
