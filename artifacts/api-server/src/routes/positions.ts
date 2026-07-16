import { Router, type IRouter } from "express";
import { eq, and } from "drizzle-orm";
import { db, positionsTable, activityTable } from "@workspace/db";
import {
  GetPositionsResponse,
  ClosePositionParams,
  ClosePositionResponse,
  MoveToBreakEvenParams,
  MoveToBreakEvenResponse,
} from "@workspace/api-zod";

const router: IRouter = Router();

router.get("/positions", async (req, res): Promise<void> => {
  const rows = await db
    .select()
    .from(positionsTable)
    .where(eq(positionsTable.isOpen, true));

  res.json(GetPositionsResponse.parse(
    rows.map(r => ({
      position_id: r.positionId,
      symbol: r.symbol,
      side: r.side,
      volume: r.volume,
      entry_price: r.entryPrice,
      current_price: r.currentPrice,
      stop_loss: r.stopLoss ?? null,
      take_profit: r.takeProfit ?? null,
      unrealized_pnl: r.unrealizedPnl,
      unrealized_pnl_pips: r.unrealizedPnlPips,
      trailing_stop_active: r.trailingStopActive,
      breakeven_moved: r.breakevenMoved,
      opened_at: r.openedAt.toISOString(),
      confluence_level: r.confluenceLevel ?? null,
      signal_source: r.signalSource ?? null,
    }))
  ));
});

router.post("/positions/:positionId/close", async (req, res): Promise<void> => {
  const raw = Array.isArray(req.params.positionId) ? req.params.positionId[0] : req.params.positionId;
  const params = ClosePositionParams.safeParse({ positionId: raw });
  if (!params.success) {
    res.status(400).json({ error: params.error.message });
    return;
  }

  const [position] = await db
    .select()
    .from(positionsTable)
    .where(and(eq(positionsTable.positionId, params.data.positionId), eq(positionsTable.isOpen, true)));

  if (!position) {
    res.status(404).json({ error: "Position not found" });
    return;
  }

  const closePrice = position.currentPrice;
  const realizedPnl = position.unrealizedPnl;

  await db
    .update(positionsTable)
    .set({
      isOpen: false,
      closedAt: new Date(),
      closedPrice: closePrice,
      realizedPnl,
    })
    .where(eq(positionsTable.positionId, params.data.positionId));

  // Log activity
  await db.insert(activityTable).values({
    id: `act_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    type: "trade_closed",
    message: `Position closed: ${position.symbol} ${position.side} @ ${closePrice.toFixed(2)} | P&L: ${realizedPnl >= 0 ? "+" : ""}${realizedPnl.toFixed(2)}`,
    symbol: position.symbol,
    pnl: realizedPnl,
  });

  res.json(ClosePositionResponse.parse({
    position_id: params.data.positionId,
    closed: true,
    close_price: closePrice,
    realized_pnl: realizedPnl,
  }));
});

router.post("/positions/:positionId/breakeven", async (req, res): Promise<void> => {
  const raw = Array.isArray(req.params.positionId) ? req.params.positionId[0] : req.params.positionId;
  const params = MoveToBreakEvenParams.safeParse({ positionId: raw });
  if (!params.success) {
    res.status(400).json({ error: params.error.message });
    return;
  }

  const [position] = await db
    .select()
    .from(positionsTable)
    .where(and(eq(positionsTable.positionId, params.data.positionId), eq(positionsTable.isOpen, true)));

  if (!position) {
    res.status(404).json({ error: "Position not found" });
    return;
  }

  if (position.breakevenMoved) {
    res.json(MoveToBreakEvenResponse.parse({
      position_id: params.data.positionId,
      success: false,
      message: "Break-even already applied",
    }));
    return;
  }

  await db
    .update(positionsTable)
    .set({ stopLoss: position.entryPrice, breakevenMoved: true })
    .where(eq(positionsTable.positionId, params.data.positionId));

  await db.insert(activityTable).values({
    id: `act_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`,
    type: "breakeven_moved",
    message: `Break-even applied: ${position.symbol} SL moved to entry ${position.entryPrice.toFixed(2)}`,
    symbol: position.symbol,
  });

  res.json(MoveToBreakEvenResponse.parse({
    position_id: params.data.positionId,
    success: true,
    message: `Stop loss moved to entry price ${position.entryPrice.toFixed(2)}`,
  }));
});

export default router;
