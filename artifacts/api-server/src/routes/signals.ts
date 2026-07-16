import { Router, type IRouter } from "express";
import { eq, desc, and, gte, count, avg } from "drizzle-orm";
import { db, signalsTable } from "@workspace/db";
import {
  GetSignalsResponse,
  GetSignalsQueryParams,
  GetSignalStatsResponse,
} from "@workspace/api-zod";

const router: IRouter = Router();

router.get("/signals", async (req, res): Promise<void> => {
  const params = GetSignalsQueryParams.safeParse(req.query);
  const limit = params.success ? (params.data.limit ?? 50) : 50;
  const status = params.success ? params.data.status : undefined;

  const conditions = [];
  if (status) {
    conditions.push(eq(signalsTable.status, status as "pending" | "validated" | "rejected" | "executed"));
  }

  const rows = await db
    .select()
    .from(signalsTable)
    .where(conditions.length > 0 ? and(...conditions) : undefined)
    .orderBy(desc(signalsTable.receivedAt))
    .limit(limit);

  res.json(GetSignalsResponse.parse(
    rows.map(r => ({
      id: r.id,
      symbol: r.symbol,
      side: r.side,
      entry_price: r.entryPrice,
      stop_loss: r.stopLoss ?? null,
      take_profit: r.takeProfit ?? null,
      status: r.status,
      rejection_reason: r.rejectionReason ?? null,
      confluence_level: r.confluenceLevel ?? null,
      source_channel: r.sourceChannel ?? null,
      raw_message: r.rawMessage ?? null,
      format_type: r.formatType ?? null,
      received_at: r.receivedAt.toISOString(),
      executed_at: r.executedAt?.toISOString() ?? null,
      position_id: r.positionId ?? null,
    }))
  ));
});

router.get("/signals/stats", async (req, res): Promise<void> => {
  const todayStart = new Date();
  todayStart.setHours(0, 0, 0, 0);

  const [todaySignals] = await db
    .select({
      total: count(),
    })
    .from(signalsTable)
    .where(gte(signalsTable.receivedAt, todayStart));

  const [validated] = await db
    .select({ cnt: count() })
    .from(signalsTable)
    .where(and(gte(signalsTable.receivedAt, todayStart), eq(signalsTable.status, "validated")));

  const [rejected] = await db
    .select({ cnt: count() })
    .from(signalsTable)
    .where(and(gte(signalsTable.receivedAt, todayStart), eq(signalsTable.status, "rejected")));

  const [executed] = await db
    .select({ cnt: count() })
    .from(signalsTable)
    .where(and(gte(signalsTable.receivedAt, todayStart), eq(signalsTable.status, "executed")));

  const [avgConf] = await db
    .select({ avg: avg(signalsTable.confluenceLevel) })
    .from(signalsTable);

  res.json(GetSignalStatsResponse.parse({
    total_today: todaySignals?.total ?? 0,
    validated_today: validated?.cnt ?? 0,
    rejected_today: rejected?.cnt ?? 0,
    executed_today: executed?.cnt ?? 0,
    win_rate_7d: 68.5, // placeholder — computed from closed positions in full implementation
    avg_confluence: Number(avgConf?.avg ?? 0),
    top_symbols: ["XAUUSD", "BTCUSD"],
  }));
});

export default router;
