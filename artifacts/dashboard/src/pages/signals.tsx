import { useGetSignals } from "@workspace/api-client-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { format } from "date-fns";
import { useState } from "react";
import { Eye, Clock, CheckCircle2, XCircle, PlayCircle } from "lucide-react";

type FilterStatus = "all" | "pending" | "validated" | "rejected" | "executed";

export default function Signals() {
  const [statusFilter, setStatusFilter] = useState<FilterStatus>("all");
  
  const { data: signals } = useGetSignals(
    statusFilter === "all" ? {} : { status: statusFilter as any },
    { query: { refetchInterval: 10000 } }
  );

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'pending': return <span className="px-2 py-1 rounded bg-yellow-500/10 text-yellow-500 text-[10px] uppercase font-bold tracking-widest flex items-center gap-1"><Clock className="h-3 w-3" /> Pending</span>;
      case 'validated': return <span className="px-2 py-1 rounded bg-green-500/10 text-green-500 text-[10px] uppercase font-bold tracking-widest flex items-center gap-1"><CheckCircle2 className="h-3 w-3" /> Validated</span>;
      case 'rejected': return <span className="px-2 py-1 rounded bg-destructive/10 text-destructive text-[10px] uppercase font-bold tracking-widest flex items-center gap-1"><XCircle className="h-3 w-3" /> Rejected</span>;
      case 'executed': return <span className="px-2 py-1 rounded bg-blue-500/10 text-blue-500 text-[10px] uppercase font-bold tracking-widest flex items-center gap-1"><PlayCircle className="h-3 w-3" /> Executed</span>;
      default: return <span className="px-2 py-1 rounded bg-muted text-muted-foreground text-[10px] uppercase font-bold tracking-widest">{status}</span>;
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Signal Audit Log</h1>
          <p className="text-sm text-muted-foreground mt-1">Monitor incoming Telegram signals and their execution state.</p>
        </div>
        <div className="w-48">
          <Select value={statusFilter} onValueChange={(val) => setStatusFilter(val as FilterStatus)}>
            <SelectTrigger className="font-mono text-sm border-border bg-card">
              <SelectValue placeholder="Filter by status" />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">ALL SIGNALS</SelectItem>
              <SelectItem value="pending">PENDING</SelectItem>
              <SelectItem value="validated">VALIDATED</SelectItem>
              <SelectItem value="rejected">REJECTED</SelectItem>
              <SelectItem value="executed">EXECUTED</SelectItem>
            </SelectContent>
          </Select>
        </div>
      </div>

      <Card>
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-muted/20 text-muted-foreground text-xs uppercase tracking-wider">
                  <th className="py-4 px-6 text-left font-medium">Time</th>
                  <th className="py-4 px-6 text-left font-medium">Symbol</th>
                  <th className="py-4 px-6 text-left font-medium">Side</th>
                  <th className="py-4 px-6 text-left font-medium">Status</th>
                  <th className="py-4 px-6 text-right font-medium">Entry</th>
                  <th className="py-4 px-6 text-right font-medium">SL</th>
                  <th className="py-4 px-6 text-right font-medium">TP</th>
                  <th className="py-4 px-6 text-center font-medium">Raw</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border/50">
                {!signals?.length ? (
                  <tr>
                    <td colSpan={8} className="py-12 text-center text-muted-foreground font-mono">
                      No signals found.
                    </td>
                  </tr>
                ) : (
                  signals.map((signal) => (
                    <tr key={signal.id} className="font-mono hover:bg-muted/30 transition-colors group">
                      <td className="py-3 px-6 text-muted-foreground">
                        {format(new Date(signal.received_at), "MMM dd, HH:mm:ss")}
                      </td>
                      <td className="py-3 px-6 font-bold">{signal.symbol}</td>
                      <td className="py-3 px-6">
                        <span className={signal.side === 'BUY' ? 'text-green-500' : 'text-destructive'}>
                          {signal.side}
                        </span>
                      </td>
                      <td className="py-3 px-6">
                        <div className="flex flex-col gap-1 items-start">
                          {getStatusBadge(signal.status)}
                          {signal.status === 'rejected' && signal.rejection_reason && (
                            <span className="text-[10px] text-destructive max-w-[120px] truncate" title={signal.rejection_reason}>
                              {signal.rejection_reason}
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-3 px-6 text-right">{signal.entry_price.toFixed(2)}</td>
                      <td className="py-3 px-6 text-right text-muted-foreground">{signal.stop_loss?.toFixed(2) || '-'}</td>
                      <td className="py-3 px-6 text-right text-muted-foreground">{signal.take_profit?.toFixed(2) || '-'}</td>
                      <td className="py-3 px-6 text-center">
                        <Dialog>
                          <DialogTrigger asChild>
                            <button className="text-muted-foreground hover:text-primary transition-colors p-1 rounded hover:bg-muted">
                              <Eye className="h-4 w-4" />
                            </button>
                          </DialogTrigger>
                          <DialogContent className="bg-card border-border sm:max-w-md">
                            <DialogHeader>
                              <DialogTitle className="font-mono">Raw Signal Message</DialogTitle>
                            </DialogHeader>
                            <div className="mt-4 p-4 bg-muted/30 border border-border rounded-md font-mono text-sm whitespace-pre-wrap">
                              {signal.raw_message || 'No raw message available.'}
                            </div>
                            <div className="mt-4 grid grid-cols-2 gap-2 text-xs font-mono text-muted-foreground">
                              <div>Source: {signal.source_channel || 'Unknown'}</div>
                              <div>Format: {signal.format_type || 'Unknown'}</div>
                              <div>Confluence: {signal.confluence_level || 0}/100</div>
                            </div>
                          </DialogContent>
                        </Dialog>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>
    </div>
  );
}
