"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Card, Empty, ErrorBanner } from "@/components/ui";
import { api } from "@/lib/api";
import { inr, pnlClass, when } from "@/lib/format";
import type { CacheSeries, PaperDashboard, StrategyRecord } from "@/lib/types";

export default function DashboardPage() {
  const [health, setHealth] = useState<string>("checking");
  const [strategies, setStrategies] = useState<StrategyRecord[]>([]);
  const [paper, setPaper] = useState<PaperDashboard | null>(null);
  const [cache, setCache] = useState<CacheSeries[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        const [healthRes, strategyRes, paperRes, cacheRes] = await Promise.all([
          api<{ status: string }>("/health"),
          api<{ strategies: StrategyRecord[] }>("/api/strategies"),
          api<PaperDashboard>("/api/paper/dashboard"),
          api<{ series: CacheSeries[] }>("/api/data/cache"),
        ]);
        setHealth(healthRes.status);
        setStrategies(strategyRes.strategies);
        setPaper(paperRes);
        setCache(cacheRes.series);
      } catch (err) {
        setHealth("offline");
        setError(err instanceof Error ? err.message : "Unable to reach the backend on port 8000.");
      }
    })();
  }, []);

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold">Dashboard</h1>
        <p className="mt-1 text-sm text-muted">Build NSE rules, backtest them, scan baskets, and paper trade locally.</p>
      </div>
      <ErrorBanner message={error} />
      <div className="grid gap-4 md:grid-cols-4">
        <Card>
          <p className="text-xs text-muted">Backend</p>
          <p className="mt-2 text-xl font-semibold capitalize">{health}</p>
        </Card>
        <Card>
          <p className="text-xs text-muted">Strategies</p>
          <p className="mt-2 text-xl font-semibold">{strategies.length}</p>
        </Card>
        <Card>
          <p className="text-xs text-muted">Active deployments</p>
          <p className="mt-2 text-xl font-semibold">{paper?.active_deployments ?? 0}</p>
        </Card>
        <Card>
          <p className="text-xs text-muted">Paper PnL</p>
          <p className={`mt-2 text-xl font-semibold ${pnlClass(paper?.total_pnl)}`}>{inr(paper?.total_pnl ?? 0)}</p>
        </Card>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Recent strategies" action={<Link className="text-xs text-accent" href="/strategies">View all</Link>}>
          {strategies.length === 0 ? (
            <Empty>No strategies yet. Create one from the builder.</Empty>
          ) : (
            <ul className="grid gap-2">
              {strategies.slice(0, 6).map((item) => (
                <li key={item.id} className="flex items-center justify-between rounded-xl bg-panel-2 px-3 py-2">
                  <div>
                    <Link href={`/strategies/${item.id}`} className="font-medium hover:text-accent">
                      {item.name}
                    </Link>
                    <p className="text-xs text-muted">
                      {item.definition.symbols.join(", ")} · {item.definition.timeframe} · {item.definition.direction}
                    </p>
                  </div>
                  <Badge tone="accent">{item.definition.timeframe}</Badge>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Paper alerts">
          {!paper?.alerts.length ? (
            <Empty>Deploy a strategy to start receiving paper-trade alerts.</Empty>
          ) : (
            <ul className="grid gap-2">
              {paper.alerts.map((alert) => (
                <li key={alert.id} className="rounded-xl bg-panel-2 px-3 py-2">
                  <p className="text-sm">{alert.message}</p>
                  <p className="text-xs text-muted">{when(alert.created_at)}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
      <Card title="Local candle cache">
        {cache.length === 0 ? (
          <Empty>Cache is empty. Open Charts or run a backtest to fetch NSE history.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-muted">
                <tr>
                  <th className="pb-2">Symbol</th>
                  <th className="pb-2">TF</th>
                  <th className="pb-2">Bars</th>
                  <th className="pb-2">Range</th>
                </tr>
              </thead>
              <tbody>
                {cache.slice(0, 12).map((row) => (
                  <tr key={`${row.symbol}-${row.timeframe}`} className="border-t border-line">
                    <td className="py-2">{row.symbol}</td>
                    <td>{row.timeframe}</td>
                    <td>{row.bars}</td>
                    <td className="text-muted">
                      {when(row.start)} → {when(row.end)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </>
  );
}
