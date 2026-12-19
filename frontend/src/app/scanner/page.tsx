"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { ScanBuilder } from "@/components/ScanBuilder";
import { Badge, Button, Card, Empty, ErrorBanner, Field, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { num, pct, pnlClass, when } from "@/lib/format";
import { SCAN_TIMEFRAMES, operandLabel } from "@/lib/strategy";
import type {
  Basket,
  SavedScan,
  ScanDefinition,
  ScanPreset,
  ScanResult,
  ScanRow,
  ScanTimeframe,
  StrategyRecord,
  Watchlist,
} from "@/lib/types";

const DEFAULT_SCAN: ScanDefinition = {
  name: "Close above SMA 20",
  timeframe: "1D",
  filters: {
    logic: "AND",
    conditions: [
      {
        left_operand: { type: "price", name: "CLOSE", offset: 0 },
        operator: ">",
        right_operand: { type: "indicator", name: "SMA", period: 20, field: "value", offset: 0 },
      },
    ],
  },
};

export default function ScannerPage() {
  const [baskets, setBaskets] = useState<Basket[]>([]);
  const [watchlists, setWatchlists] = useState<Watchlist[]>([]);
  const [strategies, setStrategies] = useState<StrategyRecord[]>([]);
  const [presets, setPresets] = useState<ScanPreset[]>([]);
  const [saved, setSaved] = useState<SavedScan[]>([]);
  const [scan, setScan] = useState<ScanDefinition>(DEFAULT_SCAN);
  const [segment, setSegment] = useState<"CASH" | "FNO" | "WATCHLIST">("CASH");
  const [basket, setBasket] = useState("NIFTY50");
  const [watchlistId, setWatchlistId] = useState("");
  const [strategyId, setStrategyId] = useState("");
  const [result, setResult] = useState<ScanResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [matchesOnly, setMatchesOnly] = useState(true);
  const [query, setQuery] = useState("");
  const [sortKey, setSortKey] = useState<"change_pct" | "volume" | "ltp" | "rsi">("change_pct");
  const [magicPrompt, setMagicPrompt] = useState("");

  async function loadMeta() {
    const [basketRes, watchRes, strategyRes, presetRes, savedRes] = await Promise.all([
      api<{ baskets: Basket[] }>("/api/scanner/baskets"),
      api<{ watchlists: Watchlist[] }>("/api/data/watchlists"),
      api<{ strategies: StrategyRecord[] }>("/api/strategies"),
      api<{ presets: ScanPreset[] }>("/api/scanner/presets"),
      api<{ scans: SavedScan[] }>("/api/scanner/saved"),
    ]);
    setBaskets(basketRes.baskets);
    setWatchlists(watchRes.watchlists);
    setStrategies(strategyRes.strategies);
    setPresets(presetRes.presets);
    setSaved(savedRes.scans);
    if (!watchlistId && watchRes.watchlists[0]) setWatchlistId(String(watchRes.watchlists[0].id));
  }

  useEffect(() => {
    void loadMeta()
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load scanner"))
      .finally(() => setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const groups = useMemo(() => {
    const map = new Map<string, ScanPreset[]>();
    for (const preset of presets) {
      map.set(preset.group, [...(map.get(preset.group) ?? []), preset]);
    }
    return [...map.entries()];
  }, [presets]);

  const filterText = scan.filters.conditions
    .map(
      (condition) =>
        `${operandLabel(condition.left_operand)} ${condition.operator.replaceAll("_", " ").toLowerCase()} ${operandLabel(condition.right_operand)}`,
    )
    .join(scan.filters.logic === "AND" ? " AND " : " OR ");

  async function runScan(nextScan = scan, fromStrategy = false) {
    setRunning(true);
    setError(null);
    setStatus(`Running ${fromStrategy ? "strategy" : nextScan.name} on the selected universe…`);
    try {
      const payload = await api<ScanResult>("/api/scanner/scan", {
        method: "POST",
        body: JSON.stringify({
          scan: fromStrategy ? undefined : nextScan,
          strategy_id: fromStrategy && strategyId ? Number(strategyId) : undefined,
          timeframe: nextScan.timeframe,
          basket: segment === "WATCHLIST" ? undefined : segment === "FNO" ? "FNO" : basket,
          watchlist_id: segment === "WATCHLIST" && watchlistId ? Number(watchlistId) : undefined,
        }),
      });
      setResult(payload);
      setStatus(
        payload.matched
          ? `${payload.matched} stock${payload.matched === 1 ? "" : "s"} passed · ${payload.scanned} scanned`
          : `No stocks passed. ${payload.scanned} symbols were scanned.`,
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scan failed");
      setStatus(null);
    } finally {
      setRunning(false);
    }
  }

  async function saveCurrent() {
    try {
      await api("/api/scanner/saved", {
        method: "POST",
        body: JSON.stringify({ name: scan.name, scan }),
      });
      await loadMeta();
      setStatus(`Saved scan “${scan.name}”.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save scan");
    }
  }

  async function applyMagicPrompt() {
    if (!magicPrompt.trim()) return;
    try {
      const payload = await api<{ scan: ScanDefinition }>("/api/scanner/magic", {
        method: "POST",
        body: JSON.stringify({ prompt: magicPrompt.trim(), timeframe: scan.timeframe }),
      });
      setScan(payload.scan);
      setStatus(`Generated filters from prompt: "${magicPrompt.trim()}"`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not parse magic filter prompt");
    }
  }

  const rows = useMemo(() => {
    const source = matchesOnly ? result?.results ?? [] : result?.all ?? [];
    const filtered = source.filter((row) => row.symbol.toLowerCase().includes(query.trim().toLowerCase()));
    return [...filtered].sort((a, b) => Number(b[sortKey] ?? 0) - Number(a[sortKey] ?? 0));
  }, [matchesOnly, query, result, sortKey]);

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold">Stock scanner</h1>
        <p className="mt-1 text-sm text-muted">
          Chartink-style NSE scans: custom filters, candle offsets, ready-made screens, cash / F&O / watchlist universes.
        </p>
      </div>
      <ErrorBanner message={error} />
      {status && <p className="text-sm text-muted">{status}</p>}

      <Card title="Ready-made scans">
        {loading ? (
          <Empty>Loading scans…</Empty>
        ) : (
          <div className="grid gap-4">
            {groups.map(([group, items]) => (
              <div key={group}>
                <p className="mb-2 text-xs uppercase tracking-wide text-muted">{group}</p>
                <div className="flex flex-wrap gap-2">
                  {items.map((preset) => (
                    <button
                      key={preset.id}
                      className="rounded-full border border-line bg-panel-2 px-3 py-1.5 text-xs hover:border-accent/60"
                      onClick={() => {
                        setScan(preset.scan);
                        void runScan(preset.scan);
                      }}
                    >
                      {preset.label}
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>

      <Card title="Create scan">
        <div className="mb-4 grid gap-3 md:grid-cols-[1fr_auto]">
          <Input
            placeholder="Magic filters: e.g. up 4% + high volume, hammer, EPS greater than 0"
            value={magicPrompt}
            onChange={(event) => setMagicPrompt(event.target.value)}
          />
          <Button variant="ghost" onClick={() => void applyMagicPrompt()}>
            Apply magic prompt
          </Button>
        </div>
        <div className="mb-4 grid gap-3 md:grid-cols-4">
          <Field label="Scan name">
            <Input value={scan.name} onChange={(event) => setScan({ ...scan, name: event.target.value })} />
          </Field>
          <Field label="Segment">
            <Select value={segment} onChange={(event) => setSegment(event.target.value as typeof segment)}>
              <option value="CASH">Cash</option>
              <option value="FNO">Futures / F&O</option>
              <option value="WATCHLIST">Watchlist</option>
            </Select>
          </Field>
          {segment === "CASH" && (
            <Field label="Cash universe">
              <Select value={basket} onChange={(event) => setBasket(event.target.value)}>
                {baskets
                  .filter((item) => item.id !== "FNO")
                  .map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.id} ({item.count})
                    </option>
                  ))}
              </Select>
            </Field>
          )}
          {segment === "WATCHLIST" && (
            <Field label="Watchlist">
              <Select value={watchlistId} onChange={(event) => setWatchlistId(event.target.value)}>
                {watchlists.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name}
                  </option>
                ))}
              </Select>
            </Field>
          )}
          <Field label="Timeframe">
            <Select
              value={scan.timeframe}
              onChange={(event) => setScan({ ...scan, timeframe: event.target.value as ScanTimeframe })}
            >
              {SCAN_TIMEFRAMES.map((item) => (
                <option key={item}>{item}</option>
              ))}
            </Select>
          </Field>
        </div>
        <ScanBuilder rules={scan.filters} onChange={(filters) => setScan({ ...scan, filters })} />
        <p className="mt-4 rounded-xl bg-panel-2 px-3 py-2 text-xs text-muted">
          Stocks that pass {scan.filters.logic === "AND" ? "all" : "any"} filters in {segment.toLowerCase()} segment on{" "}
          {scan.timeframe}: {filterText}
        </p>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button onClick={() => void runScan()} disabled={running || loading}>
            {running ? "Scanning…" : "Run scan"}
          </Button>
          <Button variant="ghost" onClick={() => void saveCurrent()}>
            Save scan
          </Button>
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Saved scans">
          {saved.length === 0 ? (
            <Empty>Save a custom scan to reuse it later.</Empty>
          ) : (
            <ul className="grid gap-2">
              {saved.map((item) => (
                <li key={item.id} className="flex items-center justify-between gap-2 rounded-xl bg-panel-2 px-3 py-2">
                  <button
                    className="text-left text-sm hover:text-accent"
                    onClick={() => {
                      setScan(item.scan);
                      void runScan(item.scan);
                    }}
                  >
                    {item.name}
                    <span className="block text-xs text-muted">{item.scan.timeframe}</span>
                  </button>
                  <Button
                    variant="ghost"
                    onClick={() =>
                      void api(`/api/scanner/saved/${item.id}`, { method: "DELETE" }).then(() => loadMeta())
                    }
                  >
                    Delete
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Scan a saved strategy">
          <div className="grid gap-3 md:grid-cols-[1fr_auto]">
            <Select value={strategyId} onChange={(event) => setStrategyId(event.target.value)}>
              <option value="">Select strategy</option>
              {strategies.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
            <Button
              variant="ghost"
              disabled={!strategyId || running}
              onClick={() => {
                const selected = strategies.find((item) => String(item.id) === strategyId);
                if (!selected) return;
                const next: ScanDefinition = {
                  name: selected.name,
                  timeframe: selected.definition.timeframe,
                  filters: selected.definition.entry_rules,
                };
                setScan(next);
                void runScan(next, true);
              }}
            >
              Run strategy scan
            </Button>
          </div>
        </Card>
      </div>

      {result && (
        <Card
          title={`${result.matched} passed · ${result.scanned} scanned · ${result.strategy} · ${result.timeframe}`}
          action={
            <div className="flex flex-wrap items-center gap-2">
              <Input
                className="w-36"
                placeholder="Filter symbol"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
              <Select className="w-36" value={sortKey} onChange={(event) => setSortKey(event.target.value as typeof sortKey)}>
                <option value="change_pct">Sort % change</option>
                <option value="volume">Sort volume</option>
                <option value="ltp">Sort close</option>
                <option value="rsi">Sort RSI</option>
              </Select>
              <Button variant="ghost" onClick={() => setMatchesOnly((value) => !value)}>
                {matchesOnly ? "Show all scanned" : "Matches only"}
              </Button>
            </div>
          }
        >
          {rows.length === 0 ? (
            <Empty>No rows to display for the current result filter.</Empty>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="text-xs text-muted">
                  <tr>
                    <th className="pb-2">Symbol</th>
                    <th className="pb-2">Date</th>
                    <th className="pb-2">Close</th>
                    <th className="pb-2">% Chg</th>
                    <th className="pb-2">Volume</th>
                    <th className="pb-2">RSI</th>
                    <th className="pb-2">SMA 20</th>
                    <th className="pb-2">52W high</th>
                    <th className="pb-2">Result</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row: ScanRow) => (
                    <tr key={row.symbol} className="border-t border-line">
                      <td className="py-2">
                        <Link className="hover:text-accent" href={`/charts?symbol=${row.symbol}`}>
                          {row.symbol}
                        </Link>
                      </td>
                      <td className="text-muted">{when(row.timestamp)}</td>
                      <td>{num(row.close ?? row.ltp)}</td>
                      <td className={pnlClass(row.change_pct)}>{pct(row.change_pct)}</td>
                      <td>{num(row.volume, 0)}</td>
                      <td>{num(row.rsi)}</td>
                      <td>{num(row.sma20)}</td>
                      <td>{num(row.high_52w)}</td>
                      <td>
                        <Badge tone={row.matched ? "up" : "neutral"}>{row.matched ? "Passed" : "Failed"}</Badge>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {result.errors.length > 0 && (
            <p className="mt-3 text-xs text-muted">
              {result.errors.length} symbols could not be scanned:{" "}
              {result.errors
                .slice(0, 6)
                .map((item) => item.symbol)
                .join(", ")}
              {result.errors.length > 6 ? "…" : ""}
            </p>
          )}
        </Card>
      )}
    </>
  );
}
