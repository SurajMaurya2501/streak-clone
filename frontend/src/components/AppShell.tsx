"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  CandlestickChart,
  Image,
  LayoutDashboard,
  LineChart,
  Radar,
  ScanSearch,
  Wallet,
  List,
} from "lucide-react";
import type { ReactNode } from "react";

const NAV = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/strategies", label: "Strategies", icon: Activity },
  { href: "/backtest", label: "Backtest", icon: LineChart },
  { href: "/scanner", label: "Scanner", icon: ScanSearch },
  { href: "/chart-match", label: "Chart match", icon: Image },
  { href: "/charts", label: "Charts", icon: CandlestickChart },
  { href: "/paper", label: "Paper trade", icon: Wallet },
  { href: "/watchlists", label: "Watchlists", icon: List },
];

export function AppShell({ children }: { children: ReactNode }) {
  const pathname = usePathname();

  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[240px_1fr]">
      <aside className="border-b border-line bg-panel/80 lg:border-b-0 lg:border-r">
        <div className="flex items-center gap-3 px-5 py-5">
          <div className="grid h-10 w-10 place-items-center rounded-2xl bg-accent text-white">
            <Radar size={20} />
          </div>
          <div>
            <p className="text-sm font-semibold">Streak Clone</p>
            <p className="text-xs text-muted">NSE strategy lab</p>
          </div>
        </div>
        <nav className="flex gap-1 overflow-x-auto px-3 pb-3 lg:grid lg:overflow-visible">
          {NAV.map((item) => {
            const active = item.href === "/" ? pathname === "/" : pathname.startsWith(item.href);
            const Icon = item.icon;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-2 rounded-xl px-3 py-2 text-sm whitespace-nowrap ${
                  active ? "bg-accent text-white" : "text-muted hover:bg-panel-2 hover:text-foreground"
                }`}
              >
                <Icon size={16} />
                {item.label}
              </Link>
            );
          })}
        </nav>
      </aside>
      <div className="min-w-0">
        <main className="mx-auto grid w-full max-w-7xl gap-5 px-4 py-6 sm:px-6">{children}</main>
        <p className="px-6 pb-6 text-xs text-muted">
          Charts by{" "}
          <a className="underline" href="https://www.tradingview.com" target="_blank" rel="noreferrer">
            TradingView
          </a>
          . Local NSE research only — paper trading, no broker orders.
        </p>
      </div>
    </div>
  );
}
