import { useGetBalance, useGetMarketData, useGetPositions, useGetBotStatus, useGetSignalStats, useGetActivity } from "@workspace/api-client-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Activity, AlertTriangle, ArrowDownRight, ArrowUpRight, CheckCircle2, Clock, DollarSign, Activity as ActivityIcon, ShieldAlert, TrendingDown, TrendingUp, XCircle, BoxSelect, Zap } from "lucide-react";
import { format } from "date-fns";
import { PieChart, Pie, Cell, ResponsiveContainer, Tooltip as RechartsTooltip } from "recharts";

export default function Dashboard() {
  const { data: botStatus } = useGetBotStatus({ query: { refetchInterval: 3000 } });
  const { data: balance } = useGetBalance({ query: { refetchInterval: 10000 } });
  const { data: marketData } = useGetMarketData({ query: { refetchInterval: 10000 } });
  const { data: positions } = useGetPositions({ query: { refetchInterval: 5000 } });
  const { data: signalStats } = useGetSignalStats({ query: { refetchInterval: 10000 } });
  const { data: activity } = useGetActivity({ limit: 10 }, { query: { refetchInterval: 5000 } });

  const totalUnrealizedPnL = positions?.reduce((acc, pos) => acc + pos.unrealized_pnl, 0) || 0;

  const signalChartData = [
    { name: 'Executed', value: signalStats?.executed_today || 0, color: '#22c55e' },
    { name: 'Rejected', value: signalStats?.rejected_today || 0, color: '#ef4444' },
    { name: 'Pending', value: (signalStats?.total_today || 0) - ((signalStats?.executed_today || 0) + (signalStats?.rejected_today || 0)), color: '#f59e0b' },
  ].filter(d => d.value > 0);

  return (
    <div className="space-y-6">
      {botStatus?.news_mode_active && (
        <div className="bg-destructive/10 border border-destructive text-destructive px-4 py-3 rounded-lg flex items-center justify-center gap-3 animate-in fade-in slide-in-from-top-4">
          <ShieldAlert className="h-5 w-5 animate-pulse" />
          <span className="font-bold tracking-widest uppercase">News Mode Active — Trading Paused</span>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Balance Card */}
        <Card className="bg-card flex flex-col">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">Account Equity</CardTitle>
            <DollarSign className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent className="flex-1 flex flex-col justify-end">
            <div className="text-2xl font-bold font-mono">
              ${balance?.equity ? balance.equity.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : '0.00'}
            </div>
            <p className="text-xs text-muted-foreground mt-1 font-mono">
              Bal: ${balance?.balance ? balance.balance.toLocaleString('en-US', { minimumFractionDigits: 2 }) : '0.00'}
            </p>
            <div className="mt-4 flex items-center text-xs">
              <span className={`font-mono font-medium ${balance?.daily_pnl && balance.daily_pnl >= 0 ? 'text-green-500' : 'text-destructive'}`}>
                {balance?.daily_pnl && balance.daily_pnl >= 0 ? '+' : ''}${balance?.daily_pnl?.toFixed(2) || '0.00'}
              </span>
              <span className="text-muted-foreground ml-2">Today</span>
            </div>
          </CardContent>
        </Card>

        {/* Live PnL Card */}
        <Card className="flex flex-col">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">Open P&L</CardTitle>
            <ActivityIcon className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent className="flex-1 flex flex-col justify-end">
            <div className={`text-2xl font-bold font-mono ${totalUnrealizedPnL >= 0 ? 'text-green-500' : 'text-destructive'}`}>
              {totalUnrealizedPnL >= 0 ? '+' : ''}${totalUnrealizedPnL.toFixed(2)}
            </div>
            <p className="text-xs text-muted-foreground mt-1 font-mono">
              {positions?.length || 0} Open Positions
            </p>
            <div className="mt-4 flex items-center text-xs gap-4">
              <div className="flex flex-col gap-1">
                <span className="text-muted-foreground text-[10px] uppercase">Margin Use</span>
                <span className="font-mono">{balance?.used_margin_percent?.toFixed(1) || '0.0'}%</span>
              </div>
              <div className="flex flex-col gap-1">
                <span className="text-muted-foreground text-[10px] uppercase">Free Margin</span>
                <span className="font-mono">${balance?.free_margin?.toLocaleString() || '0.00'}</span>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Market Data Card */}
        <Card className="flex flex-col">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">{marketData?.symbol || 'XAUUSD'}</CardTitle>
            {marketData?.trend === 'bullish' ? <TrendingUp className="h-4 w-4 text-green-500" /> : marketData?.trend === 'bearish' ? <TrendingDown className="h-4 w-4 text-destructive" /> : <ActivityIcon className="h-4 w-4 text-muted-foreground" />}
          </CardHeader>
          <CardContent className="flex-1 flex flex-col justify-end">
            <div className="flex items-baseline gap-2">
              <div className="text-2xl font-bold font-mono">
                {marketData?.current_price?.toFixed(2) || '0.00'}
              </div>
              {marketData?.change_pct !== undefined && (
                <div className={`text-xs font-mono font-medium mb-1 ${marketData.change_pct >= 0 ? 'text-green-500' : 'text-destructive'}`}>
                  {marketData.change_pct >= 0 ? '+' : ''}{marketData.change_pct.toFixed(2)}%
                </div>
              )}
            </div>
            <div className="mt-3 grid grid-cols-3 gap-2 text-xs text-muted-foreground font-mono">
              <div>
                <div className="text-[10px] uppercase">RSI</div>
                <div className={marketData?.rsi_14 && marketData.rsi_14 > 70 ? 'text-destructive' : marketData?.rsi_14 && marketData.rsi_14 < 30 ? 'text-green-500' : 'text-foreground'}>
                  {marketData?.rsi_14?.toFixed(1) || '-'}
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase">ATR</div>
                <div className="text-foreground">{marketData?.atr_14?.toFixed(2) || '-'}</div>
              </div>
              <div>
                <div className="text-[10px] uppercase">EMA</div>
                <div className="text-foreground">{marketData?.ema_50?.toFixed(2) || '-'}</div>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Signals Chart Card */}
        <Card className="flex flex-col">
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-0">
            <CardTitle className="text-sm font-medium text-muted-foreground uppercase tracking-wider">Signals Today</CardTitle>
            <Zap className="h-4 w-4 text-primary" />
          </CardHeader>
          <CardContent className="flex-1 flex flex-row items-center pt-2">
            <div className="flex-1">
              <div className="text-2xl font-bold font-mono text-primary">
                {signalStats?.total_today || 0}
              </div>
              <div className="mt-2 text-[10px] text-muted-foreground font-mono">
                Win Rate (7d): <span className="text-foreground">{signalStats?.win_rate_7d?.toFixed(1) || '0.0'}%</span>
              </div>
            </div>
            <div className="w-20 h-20">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={signalChartData.length > 0 ? signalChartData : [{ name: 'Empty', value: 1, color: '#333' }]}
                    cx="50%"
                    cy="50%"
                    innerRadius={25}
                    outerRadius={35}
                    paddingAngle={2}
                    dataKey="value"
                    stroke="none"
                  >
                    {(signalChartData.length > 0 ? signalChartData : [{ name: 'Empty', value: 1, color: '#333' }]).map((entry, index) => (
                      <Cell key={`cell-${index}`} fill={entry.color} />
                    ))}
                  </Pie>
                  {signalChartData.length > 0 && <RechartsTooltip contentStyle={{ backgroundColor: '#111', borderColor: '#333', fontSize: '12px' }} itemStyle={{ color: '#fff' }} />}
                </PieChart>
              </ResponsiveContainer>
            </div>
          </CardContent>
        </Card>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Positions Table */}
        <Card className="lg:col-span-2 flex flex-col min-h-[400px]">
          <CardHeader>
            <CardTitle className="text-lg font-bold tracking-tight uppercase">Active Positions</CardTitle>
          </CardHeader>
          <CardContent className="flex-1">
            {(!positions || positions.length === 0) ? (
              <div className="h-full flex flex-col items-center justify-center text-muted-foreground min-h-[200px]">
                <BoxSelect className="h-8 w-8 mb-2 opacity-20" />
                <p className="text-sm font-mono uppercase tracking-widest">No active positions</p>
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground text-xs uppercase tracking-wider">
                      <th className="py-3 text-left font-medium">Symbol</th>
                      <th className="py-3 text-left font-medium">Side</th>
                      <th className="py-3 text-right font-medium">Volume</th>
                      <th className="py-3 text-right font-medium">Entry</th>
                      <th className="py-3 text-right font-medium">Current</th>
                      <th className="py-3 text-right font-medium">P&L</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/50">
                    {positions.map((pos) => (
                      <tr key={pos.position_id} className="font-mono hover:bg-muted/50 transition-colors">
                        <td className="py-3 font-semibold">{pos.symbol}</td>
                        <td className="py-3">
                          <span className={`px-2 py-1 rounded text-[10px] uppercase font-bold tracking-widest ${pos.side === 'BUY' ? 'bg-green-500/10 text-green-500' : 'bg-destructive/10 text-destructive'}`}>
                            {pos.side}
                          </span>
                        </td>
                        <td className="py-3 text-right">{pos.volume}</td>
                        <td className="py-3 text-right text-muted-foreground">{pos.entry_price.toFixed(2)}</td>
                        <td className="py-3 text-right">{pos.current_price.toFixed(2)}</td>
                        <td className={`py-3 text-right font-bold ${pos.unrealized_pnl >= 0 ? 'text-green-500' : 'text-destructive'}`}>
                          {pos.unrealized_pnl >= 0 ? '+' : ''}${pos.unrealized_pnl.toFixed(2)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </CardContent>
        </Card>

        {/* Activity Feed */}
        <Card className="flex flex-col min-h-[400px]">
          <CardHeader>
            <CardTitle className="text-lg font-bold tracking-tight uppercase">System Activity</CardTitle>
          </CardHeader>
          <CardContent className="flex-1 overflow-y-auto max-h-[500px] pr-2">
            <div className="space-y-4">
              {!activity || activity.length === 0 ? (
                <div className="flex flex-col items-center justify-center text-muted-foreground h-full min-h-[200px]">
                  <Clock className="h-8 w-8 mb-2 opacity-20" />
                  <p className="text-sm font-mono uppercase tracking-widest">No recent activity</p>
                </div>
              ) : (
                activity.map((item) => {
                  let Icon = Activity;
                  let colorClass = "text-muted-foreground";

                  if (item.type.includes('signal_validated') || item.type.includes('trade_opened') || item.type.includes('bot_started') || item.type.includes('news_mode_off')) {
                    Icon = CheckCircle2;
                    colorClass = "text-green-500";
                  } else if (item.type.includes('rejected') || item.type.includes('stopped') || item.type.includes('news_mode_on')) {
                    Icon = AlertTriangle;
                    colorClass = "text-destructive";
                  } else if (item.type.includes('trade_closed') || item.type.includes('partial_close')) {
                    Icon = item.pnl && item.pnl > 0 ? ArrowUpRight : ArrowDownRight;
                    colorClass = item.pnl && item.pnl > 0 ? "text-green-500" : "text-destructive";
                  }

                  return (
                    <div key={item.id} className="flex gap-3 items-start">
                      <div className={`mt-0.5 rounded-full bg-background border border-border p-1 ${colorClass}`}>
                        <Icon className="h-3 w-3" />
                      </div>
                      <div className="flex-1 space-y-1">
                        <p className="text-sm font-medium">{item.message}</p>
                        <div className="flex items-center text-[10px] text-muted-foreground font-mono">
                          {format(new Date(item.occurred_at), "HH:mm:ss")}
                          {item.symbol && <span className="ml-2 px-1 bg-muted rounded">{item.symbol}</span>}
                          {item.pnl !== null && item.pnl !== undefined && (
                            <span className={`ml-2 ${item.pnl >= 0 ? 'text-green-500' : 'text-destructive'}`}>
                              {item.pnl >= 0 ? '+' : ''}${item.pnl.toFixed(2)}
                            </span>
                          )}
                        </div>
                      </div>
                    </div>
                  );
                })
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
