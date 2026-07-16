import { useGetBotStatus, useControlBot, getGetBotStatusQueryKey } from "@workspace/api-client-react";
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from "@/components/ui/card";
import { Power, RotateCcw, Shield, Activity, HardDrive, Wifi, ShieldAlert } from "lucide-react";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger } from "@/components/ui/alert-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { useToast } from "@/hooks/use-toast";

export default function Control() {
  const { data: botStatus } = useGetBotStatus({ query: { refetchInterval: 3000 } });
  const controlBot = useControlBot();
  const queryClient = useQueryClient();
  const { toast } = useToast();

  const handleControl = (action: "start" | "stop" | "restart") => {
    controlBot.mutate(
      { data: { action } },
      {
        onSuccess: () => {
          toast({ title: "Command Sent", description: `Successfully requested bot to ${action}.` });
          queryClient.invalidateQueries({ queryKey: getGetBotStatusQueryKey() });
        },
        onError: () => {
          toast({ title: "Command Failed", description: `Could not send ${action} command.`, variant: "destructive" });
        }
      }
    );
  };

  const formatUptime = (seconds?: number | null) => {
    if (!seconds) return '0s';
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    return `${h}h ${m}m ${s}s`;
  };

  return (
    <div className="space-y-6 max-w-4xl mx-auto">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">System Control</h1>
        <p className="text-sm text-muted-foreground mt-1">Master switches for engine execution and connectivity.</p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* Core Control */}
        <Card className="border-border shadow-lg flex flex-col">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <HardDrive className="h-5 w-5 text-primary" /> Engine Core
            </CardTitle>
            <CardDescription>Primary execution state</CardDescription>
          </CardHeader>
          <CardContent className="flex-1 flex flex-col justify-center space-y-8">
            <div className="flex flex-col items-center">
              <div className={`relative flex items-center justify-center w-32 h-32 rounded-full border-4 ${botStatus?.running ? 'border-green-500 bg-green-500/10' : 'border-destructive bg-destructive/10'} transition-colors duration-500`}>
                {botStatus?.running && <div className="absolute inset-0 rounded-full bg-green-500/20 animate-ping"></div>}
                <Power className={`h-12 w-12 ${botStatus?.running ? 'text-green-500' : 'text-destructive'}`} />
              </div>
              <h2 className="mt-6 text-2xl font-black uppercase tracking-widest font-mono">
                {botStatus?.running ? 'Running' : 'Halted'}
              </h2>
            </div>

            <div className="flex justify-center gap-4">
              {!botStatus?.running ? (
                <AlertDialog>
                  <AlertDialogTrigger asChild>
                    <button 
                      disabled={controlBot.isPending}
                      className="px-6 py-3 rounded-md bg-primary text-primary-foreground hover:bg-primary/90 font-mono font-bold uppercase tracking-wider transition-colors disabled:opacity-50 flex items-center gap-2 shadow-[0_0_15px_rgba(245,158,11,0.5)]"
                    >
                      <Power className="h-4 w-4" /> Start Engine
                    </button>
                  </AlertDialogTrigger>
                  <AlertDialogContent>
                    <AlertDialogHeader>
                      <AlertDialogTitle className="flex items-center gap-2">
                        {botStatus?.mode === 'live' && <ShieldAlert className="h-5 w-5 text-destructive" />}
                        Confirm Engine Start
                      </AlertDialogTitle>
                      <AlertDialogDescription>
                        {botStatus?.mode === 'live' ? (
                          <span className="text-destructive font-bold uppercase block mt-2 p-2 border border-destructive/50 bg-destructive/10 rounded">
                            WARNING: SYSTEM IS IN LIVE MODE. REAL FUNDS WILL BE AT RISK.
                          </span>
                        ) : (
                          "Start the trading engine in DEMO mode. No real funds will be used."
                        )}
                      </AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                      <AlertDialogCancel>Cancel</AlertDialogCancel>
                      <AlertDialogAction onClick={() => handleControl('start')} className={botStatus?.mode === 'live' ? 'bg-destructive text-destructive-foreground hover:bg-destructive/90' : 'bg-primary text-primary-foreground'}>
                        {botStatus?.mode === 'live' ? 'CONFIRM LIVE START' : 'Start Engine'}
                      </AlertDialogAction>
                    </AlertDialogFooter>
                  </AlertDialogContent>
                </AlertDialog>
              ) : (
                <>
                  <AlertDialog>
                    <AlertDialogTrigger asChild>
                      <button 
                        disabled={controlBot.isPending}
                        className="px-6 py-3 rounded-md bg-destructive text-destructive-foreground hover:bg-destructive/90 font-mono font-bold uppercase tracking-wider transition-colors disabled:opacity-50 flex items-center gap-2"
                      >
                        <Power className="h-4 w-4" /> Halt Engine
                      </button>
                    </AlertDialogTrigger>
                    <AlertDialogContent>
                      <AlertDialogHeader>
                        <AlertDialogTitle>Halt Trading Engine?</AlertDialogTitle>
                        <AlertDialogDescription>
                          This will immediately stop accepting new signals. Existing positions will remain open but trailing stops may not update.
                        </AlertDialogDescription>
                      </AlertDialogHeader>
                      <AlertDialogFooter>
                        <AlertDialogCancel>Cancel</AlertDialogCancel>
                        <AlertDialogAction onClick={() => handleControl('stop')} className="bg-destructive text-destructive-foreground">Confirm Halt</AlertDialogAction>
                      </AlertDialogFooter>
                    </AlertDialogContent>
                  </AlertDialog>

                  <button 
                    onClick={() => handleControl('restart')}
                    disabled={controlBot.isPending}
                    className="px-4 py-3 rounded-md bg-secondary border border-border text-foreground hover:bg-secondary/80 font-mono font-bold uppercase tracking-wider transition-colors disabled:opacity-50 flex items-center gap-2"
                  >
                    <RotateCcw className="h-4 w-4" />
                  </button>
                </>
              )}
            </div>
          </CardContent>
        </Card>

        {/* System Diagnostics */}
        <Card className="flex flex-col">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Activity className="h-5 w-5 text-muted-foreground" /> System Diagnostics
            </CardTitle>
          </CardHeader>
          <CardContent className="space-y-4 font-mono text-sm flex-1">
            
            <div className="p-3 bg-card border border-border rounded flex justify-between items-center">
              <span className="text-muted-foreground">Execution Mode</span>
              <span className={`px-2 py-1 rounded text-xs uppercase font-bold tracking-widest ${botStatus?.mode === 'live' ? 'bg-destructive/20 text-destructive' : 'bg-primary/20 text-primary'}`}>
                {botStatus?.mode || 'UNKNOWN'}
              </span>
            </div>

            <div className="p-3 bg-card border border-border rounded flex justify-between items-center">
              <span className="text-muted-foreground">Uptime</span>
              <span className="font-bold">{formatUptime(botStatus?.uptime_seconds)}</span>
            </div>

            <div className="p-3 bg-card border border-border rounded flex justify-between items-center">
              <span className="text-muted-foreground">Version</span>
              <span className="text-primary font-bold">v{botStatus?.version || '5.0.0'}</span>
            </div>

            <div className="pt-4 mt-4 border-t border-border">
              <h3 className="text-xs uppercase tracking-wider text-muted-foreground mb-3 flex items-center gap-2">
                <Wifi className="h-3 w-3" /> Integrations
              </h3>
              
              <div className="space-y-2">
                <div className="flex justify-between items-center p-2 bg-muted/20 rounded">
                  <span>Telegram Source</span>
                  <div className="flex items-center gap-2">
                    <span className={`h-2 w-2 rounded-full ${botStatus?.connected_telegram ? 'bg-green-500' : 'bg-destructive'}`}></span>
                    <span className={botStatus?.connected_telegram ? 'text-green-500' : 'text-destructive'}>
                      {botStatus?.connected_telegram ? 'Connected' : 'Disconnected'}
                    </span>
                  </div>
                </div>
                
                <div className="flex justify-between items-center p-2 bg-muted/20 rounded">
                  <span>cTrader Broker</span>
                  <div className="flex items-center gap-2">
                    <span className={`h-2 w-2 rounded-full ${botStatus?.connected_ctrader ? 'bg-green-500' : 'bg-destructive'}`}></span>
                    <span className={botStatus?.connected_ctrader ? 'text-green-500' : 'text-destructive'}>
                      {botStatus?.connected_ctrader ? 'Connected' : 'Disconnected'}
                    </span>
                  </div>
                </div>
              </div>
            </div>

          </CardContent>
        </Card>
      </div>
    </div>
  );
}
