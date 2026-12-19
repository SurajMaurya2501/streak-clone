"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { CandleChart } from "@/components/CandleChart";
import { EquityChart } from "@/components/EquityChart";
import { Button, Card, Empty, ErrorBanner, Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { inr, num, pct, pnlClass, when } from "@/lib/format";
import type { BacktestResult, StrategyRecord } from "@/lib/types";

function BacktestScreen() {
  const search = useSearchParams();
  const [strategies, setStrategies] = useState<StrategyRecord[]>([]);
  const [strategyId, setStrategyId] = useState(search.get("strategy") ?? "");
  const [symbol, setSymbol] = useState("");
  const [lookback, setLookback] = useState("365");
  const [result, setResult] = useState<BacktestResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);

  useEffect(() => {
    void api<{ strategies: StrategyRecord[] }>("/api/strategies")
      .then((data) => {
        setStrategies(data.strategies);
        if (!strategyId && data.strategies[0]) setStrategyId(String(data.strategies[0].id));
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load strategies"));
  }, [strategyId]);

  const selected = useMemo(
    () => strategies.find((item) => String(item.id) === strategyId),
    [strategies, strategyId],
  );

  async function run() {
    setRunning(true);
    try {
      const payload = await api<BacktestResult>("/api/backtest/run", {
        method: "POST",
        body: JSON.stringify({
          strategy_id: Number(strategyId),
          symbol: symbol || undefined,
          lookback_days: Number(lookback) || undefined,
        }),
      });
      setResult(payload);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Backtest failed");
    } finally {
      setRunning(false);
    }
  }

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold">Backtest</h1>
        <p className="mt-1 text-sm text-muted">Replay a saved strategy on cached or freshly fetched NSE candles.</p>
      </div>
      <ErrorBanner message={error} />
      <Card title="Run settings">
        <div className="grid gap-3 md:grid-cols-4">
          <Field label="Strategy">
            <Select value={strategyId} onChange={(event) => setStrategyId(event.target.value)}>
              {strategies.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Symbol override">
            <Input
              placeholder={selected?.definition.symbols.join(", ") ?? "RELIANCE"}
              value={symbol}
              onChange={(event) => setSymbol(event.target.value.toUpperCase())}
            />
          </Field>
          <Field label="Lookback days">
            <Input type="number" value={lookback} onChange={(event) => setLookback(event.target.value)} />
          </Field>
          <div className="flex items-end">
            <Button onClick={() => void run()} disabled={!strategyId || running} className="w-full">
              {running ? "Running…" : "Run backtest"}
            </Button>
          </div>
        </div>
      </Card>
      {result && (
        <>
          <div className="grid gap-3 md:grid-cols-4">
            {[
              ["Net PnL", inr(result.metrics.net_pnl), pnlClass(result.metrics.net_pnl)],
              ["Return", pct(result.metrics.return_pct), pnlClass(result.metrics.return_pct)],
              ["Win rate", `${num(result.metrics.win_rate)}%`, ""],
              ["Max DD", `${num(result.metrics.max_drawdown_pct)}%`, "text-down"],
              ["Trades", String(result.metrics.total_trades), ""],
              ["Profit factor", num(result.metrics.profit_factor), ""],
              ["Avg gain", inr(result.metrics.avg_gain), "text-up"],
              ["Avg loss", inr(result.metrics.avg_loss), "text-down"],
            ].map(([label, value, tone]) => (
              <Card key={label}>
                <p className="text-xs text-muted">{label}</p>
                <p className={`mt-2 text-lg font-semibold ${tone}`}>{value}</p>
              </Card>
            ))}
          </div>
          <Card title={`${result.strategy_name} · ${result.symbol} · ${result.timeframe}`}>
            <CandleChart candles={result.candles} markers={result.markers} />
          </Card>
          <Card title="Equity curve">
            <EquityChart points={result.equity_curve} />
          </Card>
          <Card title="Trades">
            {result.trades.length === 0 ? (
              <Empty>No trades were generated in this window.</Empty>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-sm">
                  <thead className="text-xs text-muted">
                    <tr>
                      <th className="pb-2">Symbol</th>
                      <th className="pb-2">Entry</th>
                      <th className="pb-2">Exit</th>
                      <th className="pb-2">Qty</th>
                      <th className="pb-2">PnL</th>
                      <th className="pb-2">Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {result.trades.map((trade, index) => (
                      <tr key={`${trade.entry_ts}-${index}`} className="border-t border-line">
                        <td className="py-2">{trade.symbol}</td>
                        <td>
                          {when(trade.entry_time)} @ {num(trade.entry_price)}
                        </td>
                        <td>
                          {when(trade.exit_time)} @ {num(trade.exit_price)}
                        </td>
                        <td>{trade.qty}</td>
                        <td className={pnlClass(trade.pnl)}>{inr(trade.pnl)}</td>
                        <td className="text-muted">{trade.exit_reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Card>
        </>
      )}
    </>
  );
}

export default function BacktestPage() {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Loading backtest…</p>}>
      <BacktestScreen />
    </Suspense>
  );
}
