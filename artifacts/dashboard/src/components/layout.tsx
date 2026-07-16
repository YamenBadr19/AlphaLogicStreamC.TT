import { Link, useLocation } from "wouter";
import { Activity, BarChart2, Globe, Settings, ShieldAlert, Zap, LayoutDashboard, BoxSelect } from "lucide-react";
import { useGetBotStatus } from "@workspace/api-client-react";

export default function Layout({ children }: { children: React.ReactNode }) {
  const [location] = useLocation();
  const { data: botStatus } = useGetBotStatus({ query: { refetchInterval: 3000 } });

  const navItems = [
    { href: "/", label: "Dashboard", icon: LayoutDashboard },
    { href: "/signals", label: "Signals Audit", icon: Activity },
    { href: "/positions", label: "Positions", icon: BoxSelect },
    { href: "/news", label: "News Mode", icon: Globe },
    { href: "/control", label: "Control Panel", icon: Settings },
  ];

  return (
    <div className="flex h-[100dvh] w-full bg-background overflow-hidden text-foreground">
      {/* Sidebar */}
      <div className="w-64 border-r border-border bg-card flex flex-col hidden md:flex">
        <div className="p-6 border-b border-border flex items-center gap-3">
          <Zap className="h-6 w-6 text-primary" />
          <h1 className="font-bold tracking-tight text-lg">GOLD BLUEPRINT</h1>
        </div>
        
        {/* Status Mini */}
        <div className="px-6 py-4 border-b border-border flex items-center justify-between">
          <div className="text-xs text-muted-foreground uppercase font-semibold">System Status</div>
          <div className="flex items-center gap-2">
            <span className="relative flex h-2 w-2">
              {botStatus?.running && <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-green-400 opacity-75"></span>}
              <span className={`relative inline-flex rounded-full h-2 w-2 ${botStatus?.running ? 'bg-green-500' : 'bg-red-500'}`}></span>
            </span>
            <span className="text-xs font-mono">{botStatus?.running ? 'ONLINE' : 'OFFLINE'}</span>
          </div>
        </div>

        <nav className="flex-1 py-4 flex flex-col gap-1 px-3 overflow-y-auto">
          {navItems.map((item) => {
            const isActive = location === item.href;
            return (
              <Link key={item.href} href={item.href} className={`flex items-center gap-3 px-3 py-2 rounded-md transition-colors ${isActive ? 'bg-primary/10 text-primary font-medium' : 'text-muted-foreground hover:bg-secondary hover:text-foreground'}`}>
                <item.icon className="h-4 w-4" />
                <span className="text-sm">{item.label}</span>
              </Link>
            );
          })}
        </nav>

        {botStatus?.news_mode_active && (
          <div className="m-4 p-3 bg-destructive/10 border border-destructive/20 rounded-md flex items-start gap-2">
            <ShieldAlert className="h-4 w-4 text-destructive shrink-0 mt-0.5" />
            <div>
              <p className="text-xs font-semibold text-destructive uppercase">News Mode Active</p>
              <p className="text-[10px] text-muted-foreground mt-0.5">Trading paused due to high-impact events.</p>
            </div>
          </div>
        )}

        <div className="p-4 border-t border-border flex flex-col gap-1 text-[10px] font-mono text-muted-foreground">
          <div className="flex justify-between"><span>MODE</span><span className={botStatus?.mode === 'live' ? 'text-destructive font-bold' : 'text-primary'}>{botStatus?.mode?.toUpperCase() || 'UNKNOWN'}</span></div>
          <div className="flex justify-between"><span>VERSION</span><span>v{botStatus?.version || '5.0.0'}</span></div>
        </div>
      </div>

      {/* Main Content */}
      <main className="flex-1 flex flex-col h-full overflow-hidden">
        {/* Mobile Nav Header (Placeholder for simple responsive) */}
        <header className="md:hidden flex items-center justify-between p-4 border-b border-border bg-card">
          <div className="flex items-center gap-2">
            <Zap className="h-5 w-5 text-primary" />
            <h1 className="font-bold tracking-tight">GOLD BLUEPRINT</h1>
          </div>
        </header>

        <div className="flex-1 overflow-y-auto p-4 md:p-6 lg:p-8">
          {children}
        </div>
      </main>
    </div>
  );
}
