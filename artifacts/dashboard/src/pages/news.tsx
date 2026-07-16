import { useGetNewsStatus } from "@workspace/api-client-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { format } from "date-fns";
import { AlertCircle, Calendar, ShieldAlert, ShieldCheck } from "lucide-react";

export default function News() {
  const { data: newsStatus } = useGetNewsStatus({ query: { refetchInterval: 10000 } });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">News Avoidance Mode</h1>
        <p className="text-sm text-muted-foreground mt-1">Automatic suspension of trading during high-impact macroeconomic events.</p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <Card className={`md:col-span-1 border-2 ${newsStatus?.news_mode_active ? 'border-destructive bg-destructive/5' : 'border-green-500/50 bg-green-500/5'}`}>
          <CardHeader className="text-center pb-2">
            <CardTitle className="text-sm font-medium uppercase tracking-wider text-muted-foreground">Current Status</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col items-center justify-center pt-4 pb-8">
            {newsStatus?.news_mode_active ? (
              <>
                <div className="relative mb-6">
                  <div className="absolute inset-0 bg-destructive/20 rounded-full animate-ping blur-xl"></div>
                  <ShieldAlert className="h-20 w-20 text-destructive relative z-10 animate-pulse" />
                </div>
                <h2 className="text-3xl font-black text-destructive tracking-tight uppercase">Active</h2>
                <p className="mt-2 text-sm text-center text-muted-foreground max-w-[200px]">
                  Trading paused due to {newsStatus.news_mode_reason || 'upcoming high impact events'}.
                </p>
                {newsStatus.news_mode_until && (
                  <div className="mt-4 inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-background border border-border text-xs font-mono">
                    <Clock className="h-3 w-3 text-primary" />
                    Until {format(new Date(newsStatus.news_mode_until), "HH:mm")}
                  </div>
                )}
              </>
            ) : (
              <>
                <ShieldCheck className="h-20 w-20 text-green-500 mb-6" />
                <h2 className="text-3xl font-black text-green-500 tracking-tight uppercase">Inactive</h2>
                <p className="mt-2 text-sm text-center text-muted-foreground max-w-[200px]">
                  No conflicting events. Trading operations normal.
                </p>
              </>
            )}
          </CardContent>
        </Card>

        <Card className="md:col-span-2 flex flex-col">
          <CardHeader className="flex flex-row items-center justify-between pb-2 border-b border-border">
            <CardTitle className="text-lg font-bold">Upcoming Events Filter</CardTitle>
            <Calendar className="h-5 w-5 text-muted-foreground" />
          </CardHeader>
          <CardContent className="p-0 flex-1">
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="bg-muted/20 text-muted-foreground text-[10px] uppercase tracking-wider font-mono">
                    <th className="py-3 px-4 text-left font-medium">Time</th>
                    <th className="py-3 px-4 text-left font-medium">Currency</th>
                    <th className="py-3 px-4 text-left font-medium">Event</th>
                    <th className="py-3 px-4 text-right font-medium">Impact</th>
                    <th className="py-3 px-4 text-right font-medium">ETA</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border/50">
                  {(!newsStatus?.upcoming_events || newsStatus.upcoming_events.length === 0) ? (
                    <tr>
                      <td colSpan={5} className="py-12 text-center text-muted-foreground font-mono">
                        No upcoming events listed.
                      </td>
                    </tr>
                  ) : (
                    newsStatus.upcoming_events.map((event, idx) => (
                      <tr key={idx} className={`font-mono hover:bg-muted/30 transition-colors ${event.impact === 'high' ? 'bg-destructive/5' : ''}`}>
                        <td className="py-3 px-4 text-muted-foreground">
                          {format(new Date(event.scheduled_at), "HH:mm")}
                        </td>
                        <td className="py-3 px-4 font-bold">{event.currency}</td>
                        <td className="py-3 px-4 font-sans max-w-[200px] truncate" title={event.title}>{event.title}</td>
                        <td className="py-3 px-4 text-right">
                          <span className={`px-2 py-0.5 rounded text-[10px] uppercase font-bold tracking-widest ${
                            event.impact === 'high' ? 'bg-destructive/20 text-destructive' : 
                            event.impact === 'medium' ? 'bg-yellow-500/20 text-yellow-500' : 
                            'bg-muted text-muted-foreground'
                          }`}>
                            {event.impact}
                          </span>
                        </td>
                        <td className="py-3 px-4 text-right font-bold">
                          {event.minutes_until <= 0 ? 'NOW' : 
                           event.minutes_until < 60 ? `${event.minutes_until}m` : 
                           `${Math.floor(event.minutes_until / 60)}h ${event.minutes_until % 60}m`}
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
    </div>
  );
}

// Quick component inline
function Clock(props: any) {
  return <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...props}><circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/></svg>;
}
