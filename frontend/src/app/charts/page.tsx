"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { CandleChart } from "@/components/CandleChart";
import { Badge, Button, Card, ErrorBanner, Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { num, pct, pnlClass } from "@/lib/format";
import { TIMEFRAMES } from "@/lib/strategy";
import type { Technicals, Timeframe } from "@/lib/types";

function ChartsScreen() {
  const search = useSearchParams();
  const [symbol, setSymbol] = useState(search.get("symbol") ?? "RELIANCE");
  const [timeframe, setTimeframe] = useState<Timeframe>("1D");
  const [data, setData] = useState<Technicals | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function load(nextSymbol = symbol, nextTf = timeframe) {
    setLoading(true);
    try {
      const payload = await api<Technicals>(
        `/api/technicals/${encodeURIComponent(nextSymbol)}?timeframe=${nextTf}`,
      );
      setData(payload);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load chart");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const overlays = useMemo(
    () =>
      data
        ? [
            { name: "EMA 20", color: "#4f8cff", data: data.overlays.ema20 },
            { name: "EMA 50", color: "#f59e0b", data: data.overlays.ema50 },
            { name: "Supertrend", color: "#22c55e", data: data.overlays.supertrend },
          ]
        : [],
    [data],
  );

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold">Charts</h1>
        <p className="mt-1 text-sm text-muted">Candles, overlays, pivots, and a multi-timeframe technical snapshot.</p>
      </div>
      <ErrorBanner message={error} />
      <Card>
        <div className="grid gap-3 md:grid-cols-4">
          <Field label="Symbol">
            <Input value={symbol} onChange={(event) => setSymbol(event.target.value.toUpperCase())} />
          </Field>
          <Field label="Timeframe">
            <Select value={timeframe} onChange={(event) => setTimeframe(event.target.value as Timeframe)}>
              {TIMEFRAMES.map((item) => (
                <option key={item}>{item}</option>
              ))}
            </Select>
          </Field>
          <div className="flex items-end">
            <Button className="w-full" onClick={() => void load()} disabled={loading}>
              {loading ? "Loading…" : "Load chart"}
            </Button>
          </div>
        </div>
      </Card>
      {data && (
        <>
          <div className="grid gap-3 md:grid-cols-4">
            <Card>
              <p className="text-xs text-muted">{data.symbol}</p>
              <p className="mt-2 text-2xl font-semibold">{num(data.ltp)}</p>
              <p className={pnlClass(data.change_pct)}>{pct(data.change_pct)}</p>
            </Card>
            <Card>
              <p className="text-xs text-muted">Technical gauge</p>
              <p className="mt-2 text-2xl font-semibold">{data.summary.gauge}</p>
              <p className="text-sm text-muted">Score {data.summary.score}</p>
            </Card>
            <Card>
              <p className="text-xs text-muted">Votes</p>
              <p className="mt-2 text-sm">
                <span className="text-up">{data.summary.buys} buy</span> ·{" "}
                <span className="text-down">{data.summary.sells} sell</span> · {data.summary.neutrals} neutral
              </p>
            </Card>
            <Card>
              <p className="text-xs text-muted">Pivots</p>
              <p className="mt-2 text-sm">
                PP {num(data.pivots?.pivot)} · R1 {num(data.pivots?.r1)} · S1 {num(data.pivots?.s1)}
              </p>
            </Card>
          </div>
          <Card title={`${data.symbol} ${data.timeframe}`}>
            <CandleChart candles={data.candles} overlays={overlays} />
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Indicator votes">
              <ul className="grid gap-2">
                {data.summary.votes.map((vote) => (
                  <li key={vote.name} className="flex items-center justify-between rounded-xl bg-panel-2 px-3 py-2 text-sm">
                    <span>
                      {vote.name} · {num(vote.value, 4)}
                    </span>
                    <Badge tone={vote.signal === "BUY" ? "up" : vote.signal === "SELL" ? "down" : "neutral"}>
                      {vote.signal}
                    </Badge>
                  </li>
                ))}
              </ul>
            </Card>
            <Card title="Multi-timeframe">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-muted">
                  <tr>
                    <th className="pb-2">TF</th>
                    <th className="pb-2">Close</th>
                    <th className="pb-2">RSI</th>
                    <th className="pb-2">Trend</th>
                  </tr>
                </thead>
                <tbody>
                  {data.multi_timeframe.map((row) => (
                    <tr key={row.timeframe} className="border-t border-line">
                      <td className="py-2">{row.timeframe}</td>
                      <td>{num(row.close)}</td>
                      <td>{num(row.rsi14)}</td>
                      <td className={row.trend === "UP" ? "text-up" : "text-down"}>{row.trend}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          </div>
        </>
      )}
    </>
  );
}

export default function ChartsPage() {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Loading charts…</p>}>
      <ChartsScreen />
    </Suspense>
  );
}
