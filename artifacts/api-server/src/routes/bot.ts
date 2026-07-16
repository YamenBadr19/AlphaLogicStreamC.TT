import { Router, type IRouter } from "express";
import { eq, desc, count, sql } from "drizzle-orm";
import { db, botStateTable, activityTable, signalsTable } from "@workspace/db";
import {
  ControlBotBody,
  GetBotStatusResponse,
  ControlBotResponse,
  GetActivityResponse,
  GetActivityQueryParams,
} from "@workspace/api-zod";

const router: IRouter = Router();

// Ensure singleton bot_state row exists
async function ensureBotState() {
  const existing = await db.select().from(botStateTable).where(eq(botStateTable.id, "singleton"));
  if (existing.length === 0) {
    await db.insert(botStateTable).values({
      id: "singleton",
      running: false,
      mode: "demo",
      version: "5.0.0",
      connectedTelegram: false,
      connectedCtrader: false,
      newsModeActive: false,
      balance: 0,
      equity: 0,
      freeMargin: 0,
      usedMargin: 0,
      usedMarginPercent: 0,
      dailyPnl: 0,
      openPositionsCount: 0,
    });
  }
}

router.get("/bot/status", async (req, res): Promise<void> => {
  await ensureBotState();
  const [state] = await db.select().from(botStateTable).where(eq(botStateTable.id, "singleton"));
  const now = new Date();
  const uptimeSeconds = state.running && state.startedAt
    ? Math.floor((now.getTime() - new Date(state.startedAt).getTime()) / 1000)
    : null;

  res.json(GetBotStatusResponse.parse({
    running: state.running,
    mode: state.mode,
    uptime_seconds: uptimeSeconds,
    connected_telegram: state.connectedTelegram,
    connected_ctrader: state.connectedCtrader,
    news_mode_active: state.newsModeActive,
    version: state.version,
    last_signal_at: state.lastSignalAt?.toISOString() ?? null,
    open_positions_count: state.openPositionsCount,
    daily_pnl: state.dailyPnl,
  }));
});

router.post("/bot/control", async (req, res): Promise<void> => {
  const parsed = ControlBotBody.safeParse(req.body);
  if (!parsed.success) {
    res.status(400).json({ error: parsed.error.message });
    return;
  }
  await ensureBotState();
  const { action } = parsed.data;

  let updates: Partial<typeof botStateTable.$inferInsert> = { updatedAt: new Date() };
  let activityType = "bot_started";
  let activityMsg = "";

  if (action === "start") {
    updates = { ...updates, running: true, startedAt: new Date() };
    activityMsg = "Bot started";
    activityType = "bot_started";
  } else if (action === "stop") {
    updates = { ...updates, running: false };
    activityMsg = "Bot stopped";
    activityType = "bot_stopped";
  } else if (action === "restart") {
    updates = { ...updates, running: true, startedAt: new Date() };
    activityMsg = "Bot restarted";
    activityType = "bot_started";
  }

  await db.update(botStateTable).set(updates).where(eq(botStateTable.id, "singleton"));

  // Log activity
  await db.insert(activityTable).values({
    id: `act_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    type: activityType,
    message: activityMsg,
  });

  const [state] = await db.select().from(botStateTable).where(eq(botStateTable.id, "singleton"));
  const uptimeSeconds = state.running && state.startedAt
    ? Math.floor((new Date().getTime() - new Date(state.startedAt).getTime()) / 1000)
    : null;

  res.json(ControlBotResponse.parse({
    running: state.running,
    mode: state.mode,
    uptime_seconds: uptimeSeconds,
    connected_telegram: state.connectedTelegram,
    connected_ctrader: state.connectedCtrader,
    news_mode_active: state.newsModeActive,
    version: state.version,
    last_signal_at: state.lastSignalAt?.toISOString() ?? null,
    open_positions_count: state.openPositionsCount,
    daily_pnl: state.dailyPnl,
  }));
});

router.get("/activity", async (req, res): Promise<void> => {
  const params = GetActivityQueryParams.safeParse(req.query);
  const limit = params.success ? (params.data.limit ?? 20) : 20;

  const rows = await db
    .select()
    .from(activityTable)
    .orderBy(desc(activityTable.occurredAt))
    .limit(limit);

  res.json(GetActivityResponse.parse(
    rows.map(r => ({
      id: r.id,
      type: r.type,
      message: r.message,
      symbol: r.symbol ?? null,
      pnl: r.pnl ?? null,
      occurred_at: r.occurredAt.toISOString(),
    }))
  ));
});

export default router;
