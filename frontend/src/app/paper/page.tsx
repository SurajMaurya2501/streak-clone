"use client";

import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, ErrorBanner, Field, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { inr, num, pnlClass, when } from "@/lib/format";
import type { PaperAlert, PaperDeployment, PaperPosition, PaperTrade, StrategyRecord } from "@/lib/types";

export default function PaperPage() {
  const [strategies, setStrategies] = useState<StrategyRecord[]>([]);
  const [strategyId, setStrategyId] = useState("");
  const [deployments, setDeployments] = useState<PaperDeployment[]>([]);
  const [positions, setPositions] = useState<PaperPosition[]>([]);
  const [trades, setTrades] = useState<PaperTrade[]>([]);
  const [alerts, setAlerts] = useState<PaperAlert[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function load() {
    try {
      const [strategyRes, deployRes, posRes, tradeRes, alertRes] = await Promise.all([
        api<{ strategies: StrategyRecord[] }>("/api/strategies"),
        api<{ deployments: PaperDeployment[] }>("/api/paper/deployments"),
        api<{ positions: PaperPosition[] }>("/api/paper/positions"),
        api<{ trades: PaperTrade[] }>("/api/paper/trades"),
        api<{ alerts: PaperAlert[] }>("/api/paper/alerts"),
      ]);
      setStrategies(strategyRes.strategies);
      if (!strategyId && strategyRes.strategies[0]) setStrategyId(String(strategyRes.strategies[0].id));
      setDeployments(deployRes.deployments);
      setPositions(posRes.positions);
      setTrades(tradeRes.trades);
      setAlerts(alertRes.alerts);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load paper trading");
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function deploy() {
    setBusy(true);
    try {
      await api("/api/paper/deploy", { method: "POST", body: JSON.stringify({ strategy_id: Number(strategyId) }) });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Deploy failed");
    } finally {
      setBusy(false);
    }
  }

  async function poll() {
    setBusy(true);
    try {
      await api("/api/paper/poll", { method: "POST" });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Poll failed");
    } finally {
      setBusy(false);
    }
  }

  async function kill(id: number) {
    await api(`/api/paper/deployments/${id}/kill`, { method: "POST" });
    await load();
  }

  async function close(id: number) {
    await api(`/api/paper/positions/${id}/close`, { method: "POST" });
    await load();
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Paper trading</h1>
          <p className="mt-1 text-sm text-muted">Simulate live deployments against the latest candles. No broker orders.</p>
        </div>
        <Button variant="ghost" onClick={() => void poll()} disabled={busy}>
          Poll now
        </Button>
      </div>
      <ErrorBanner message={error} />
      <Card title="Deploy a strategy">
        <div className="grid gap-3 md:grid-cols-[1fr_auto]">
          <Field label="Strategy">
            <Select value={strategyId} onChange={(event) => setStrategyId(event.target.value)}>
              {strategies.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
          </Field>
          <div className="flex items-end">
            <Button onClick={() => void deploy()} disabled={!strategyId || busy}>
              Deploy
            </Button>
          </div>
        </div>
      </Card>
      <Card title="Deployments">
        {deployments.length === 0 ? (
          <Empty>No paper deployments yet.</Empty>
        ) : (
          <div className="grid gap-3">
            {deployments.map((item) => (
              <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-panel-2 px-3 py-3">
                <div>
                  <p className="font-medium">{item.name}</p>
                  <p className="text-xs text-muted">
                    Started {when(item.started_at)} · {item.open_positions} open · {item.closed_trades} closed
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={item.status === "active" ? "up" : "neutral"}>{item.status}</Badge>
                  <span className={pnlClass(item.total_pnl)}>{inr(item.total_pnl)}</span>
                  {item.status === "active" && (
                    <Button variant="danger" onClick={() => void kill(item.id)}>
                      Kill
                    </Button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
      <Card title="Open positions">
        {positions.length === 0 ? (
          <Empty>No open paper positions.</Empty>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="text-xs text-muted">
                <tr>
                  <th className="pb-2">Symbol</th>
                  <th className="pb-2">Qty</th>
                  <th className="pb-2">Entry</th>
                  <th className="pb-2">Last</th>
                  <th className="pb-2">PnL</th>
                  <th className="pb-2"></th>
                </tr>
              </thead>
              <tbody>
                {positions.map((pos) => (
                  <tr key={pos.id} className="border-t border-line">
                    <td className="py-2">
                      {pos.symbol} {pos.direction}
                    </td>
                    <td>{pos.qty}</td>
                    <td>{num(pos.entry_price)}</td>
                    <td>{num(pos.last_price)}</td>
                    <td className={pnlClass(pos.unrealized_pnl)}>{inr(pos.unrealized_pnl)}</td>
                    <td>
                      <Button variant="ghost" onClick={() => void close(pos.id)}>
                        Close
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Closed trades">
          {trades.length === 0 ? (
            <Empty>No closed paper trades yet.</Empty>
          ) : (
            <ul className="grid gap-2">
              {trades.slice(0, 12).map((trade) => (
                <li key={trade.id} className="flex items-center justify-between rounded-xl bg-panel-2 px-3 py-2 text-sm">
                  <span>
                    {trade.symbol} · {trade.exit_reason}
                  </span>
                  <span className={pnlClass(trade.pnl)}>{inr(trade.pnl)}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Alerts">
          {alerts.length === 0 ? (
            <Empty>Alerts appear after deploy or poll.</Empty>
          ) : (
            <ul className="grid gap-2">
              {alerts.slice(0, 12).map((alert) => (
                <li key={alert.id} className="rounded-xl bg-panel-2 px-3 py-2 text-sm">
                  <p>{alert.message}</p>
                  <p className="text-xs text-muted">{when(alert.created_at)}</p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>
    </>
  );
}
