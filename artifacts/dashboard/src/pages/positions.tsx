import { useGetPositions, useClosePosition, useMoveToBreakEven, getGetPositionsQueryKey } from "@workspace/api-client-react";
import { Card, CardContent } from "@/components/ui/card";
import { format } from "date-fns";
import { ShieldAlert, X, AlertTriangle, ShieldCheck } from "lucide-react";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { useToast } from "@/hooks/use-toast";

export default function Positions() {
  const { data: positions } = useGetPositions({ query: { refetchInterval: 5000 } });
  const closePosition = useClosePosition();
  const moveToBE = useMoveToBreakEven();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const handleClose = (id: string) => {
    closePosition.mutate(
      { positionId: id },
      {
        onSuccess: (data) => {
          toast({ title: "Position Closed", description: `Closed at ${data.close_price} for $${data.realized_pnl.toFixed(2)} P&L` });
          queryClient.invalidateQueries({ queryKey: getGetPositionsQueryKey() });
        },
        onError: () => {
          toast({ title: "Error", description: "Failed to close position", variant: "destructive" });
        }
      }
    );
  };

  const handleBreakEven = (id: string) => {
    moveToBE.mutate(
      { positionId: id },
      {
        onSuccess: (data) => {
          toast({ title: "Stop Loss Moved", description: data.message });
          queryClient.invalidateQueries({ queryKey: getGetPositionsQueryKey() });
        },
        onError: () => {
          toast({ title: "Error", description: "Failed to move stop loss", variant: "destructive" });
        }
      }
    );
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Position Manager</h1>
        <p className="text-sm text-muted-foreground mt-1">Manage active trades, unrealized P&L, and trailing stops.</p>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-3 gap-4">
        {!positions?.length ? (
          <div className="col-span-full py-12 flex flex-col items-center justify-center text-muted-foreground border border-dashed border-border rounded-lg bg-card/50">
            <ShieldAlert className="h-10 w-10 mb-4 opacity-20" />
            <p className="font-mono text-sm">No active positions</p>
          </div>
        ) : (
          positions.map((pos) => (
            <Card key={pos.position_id} className="bg-card border-border overflow-hidden flex flex-col relative">
              <div className={`h-1 w-full absolute top-0 left-0 ${pos.unrealized_pnl >= 0 ? 'bg-green-500' : 'bg-destructive'}`} />
              <CardContent className="p-5 flex-1 flex flex-col pt-6">
                <div className="flex justify-between items-start mb-4">
                  <div>
                    <div className="flex items-center gap-2 mb-1">
                      <span className="font-bold text-lg">{pos.symbol}</span>
                      <span className={`px-1.5 py-0.5 rounded text-[10px] uppercase font-bold tracking-widest ${pos.side === 'BUY' ? 'bg-green-500/20 text-green-500' : 'bg-destructive/20 text-destructive'}`}>
                        {pos.side}
                      </span>
                      {pos.breakeven_moved && (
                        <span className="bg-primary/20 text-primary p-0.5 rounded" title="Break-Even Active">
                          <ShieldCheck className="h-3 w-3" />
                        </span>
                      )}
                    </div>
                    <div className="text-[10px] text-muted-foreground font-mono">
                      Vol: {pos.volume} | Opened: {format(new Date(pos.opened_at), "HH:mm")}
                    </div>
                  </div>
                  <div className={`text-right font-mono font-bold text-xl ${pos.unrealized_pnl >= 0 ? 'text-green-500' : 'text-destructive'}`}>
                    {pos.unrealized_pnl >= 0 ? '+' : ''}${pos.unrealized_pnl.toFixed(2)}
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-4 mb-6 font-mono text-sm flex-1">
                  <div className="space-y-1">
                    <div className="text-muted-foreground text-[10px] uppercase">Entry Price</div>
                    <div>{pos.entry_price.toFixed(2)}</div>
                  </div>
                  <div className="space-y-1">
                    <div className="text-muted-foreground text-[10px] uppercase">Current Price</div>
                    <div className={pos.side === 'BUY' ? (pos.current_price > pos.entry_price ? 'text-green-500' : 'text-destructive') : (pos.current_price < pos.entry_price ? 'text-green-500' : 'text-destructive')}>
                      {pos.current_price.toFixed(2)}
                    </div>
                  </div>
                  <div className="space-y-1">
                    <div className="text-muted-foreground text-[10px] uppercase">Stop Loss</div>
                    <div className={pos.breakeven_moved ? 'text-primary' : ''}>{pos.stop_loss?.toFixed(2) || 'None'}</div>
                  </div>
                  <div className="space-y-1">
                    <div className="text-muted-foreground text-[10px] uppercase">Take Profit</div>
                    <div>{pos.take_profit?.toFixed(2) || 'None'}</div>
                  </div>
                </div>

                <div className="flex gap-2 mt-auto">
                  <AlertDialog>
                    <AlertDialogTrigger asChild>
                      <button 
                        disabled={pos.breakeven_moved || moveToBE.isPending}
                        className="flex-1 px-3 py-2 rounded-md bg-secondary text-secondary-foreground border border-secondary-border hover:bg-secondary/80 font-mono text-xs uppercase font-bold transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                      >
                        <ShieldCheck className="h-3 w-3" /> BE
                      </button>
                    </AlertDialogTrigger>
                    <AlertDialogContent>
                      <AlertDialogHeader>
                        <AlertDialogTitle>Move Stop Loss to Break-Even?</AlertDialogTitle>
                        <AlertDialogDescription>
                          This will move the stop loss to the entry price ({pos.entry_price.toFixed(2)}). This action cannot be undone.
                        </AlertDialogDescription>
                      </AlertDialogHeader>
                      <AlertDialogFooter>
                        <AlertDialogCancel>Cancel</AlertDialogCancel>
                        <AlertDialogAction onClick={() => handleBreakEven(pos.position_id)} className="bg-primary text-primary-foreground">Move to BE</AlertDialogAction>
                      </AlertDialogFooter>
                    </AlertDialogContent>
                  </AlertDialog>

                  <AlertDialog>
                    <AlertDialogTrigger asChild>
                      <button 
                        disabled={closePosition.isPending}
                        className="flex-[2] px-3 py-2 rounded-md bg-destructive text-destructive-foreground hover:bg-destructive/90 font-mono text-xs uppercase font-bold transition-colors disabled:opacity-50 disabled:cursor-not-allowed flex items-center justify-center gap-2"
                      >
                        <X className="h-3 w-3" /> Close Position
                      </button>
                    </AlertDialogTrigger>
                    <AlertDialogContent>
                      <AlertDialogHeader>
                        <AlertDialogTitle>Close Position {pos.symbol}?</AlertDialogTitle>
                        <AlertDialogDescription>
                          You are about to close this {pos.side} position. 
                          Estimated P&L: <span className={pos.unrealized_pnl >= 0 ? 'text-green-500' : 'text-destructive'}>${pos.unrealized_pnl.toFixed(2)}</span>
                        </AlertDialogDescription>
                      </AlertDialogHeader>
                      <AlertDialogFooter>
                        <AlertDialogCancel>Cancel</AlertDialogCancel>
                        <AlertDialogAction onClick={() => handleClose(pos.position_id)} className="bg-destructive text-destructive-foreground">Confirm Close</AlertDialogAction>
                      </AlertDialogFooter>
                    </AlertDialogContent>
                  </AlertDialog>
                </div>
              </CardContent>
            </Card>
          ))
        )}
      </div>
    </div>
  );
}
