"use client";

import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, ErrorBanner, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";
import type { Watchlist } from "@/lib/types";

export default function WatchlistsPage() {
  const [watchlists, setWatchlists] = useState<Watchlist[]>([]);
  const [name, setName] = useState("My list");
  const [symbols, setSymbols] = useState("RELIANCE, TCS, INFY");
  const [error, setError] = useState<string | null>(null);
  const [syncing, setSyncing] = useState<number | null>(null);

  async function load() {
    try {
      const data = await api<{ watchlists: Watchlist[] }>("/api/data/watchlists");
      setWatchlists(data.watchlists);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load watchlists");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function create() {
    try {
      await api("/api/data/watchlists", {
        method: "POST",
        body: JSON.stringify({
          name,
          symbols: symbols
            .split(",")
            .map((item) => item.trim())
            .filter(Boolean),
        }),
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create watchlist");
    }
  }

  async function sync(id: number) {
    setSyncing(id);
    try {
      await api("/api/data/sync", {
        method: "POST",
        body: JSON.stringify({ watchlist_id: id, timeframes: ["1D"], lookback_days: 365 }),
      });
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sync failed");
    } finally {
      setSyncing(null);
    }
  }

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold">Watchlists</h1>
        <p className="mt-1 text-sm text-muted">Group NSE symbols, then sync daily candles into the local cache.</p>
      </div>
      <ErrorBanner message={error} />
      <Card title="Create watchlist">
        <div className="grid gap-3 md:grid-cols-[1fr_2fr_auto]">
          <Field label="Name">
            <Input value={name} onChange={(event) => setName(event.target.value)} />
          </Field>
          <Field label="Symbols">
            <Input value={symbols} onChange={(event) => setSymbols(event.target.value)} />
          </Field>
          <div className="flex items-end">
            <Button onClick={() => void create()}>Save</Button>
          </div>
        </div>
      </Card>
      <Card title="Saved lists">
        {watchlists.length === 0 ? (
          <Empty>No watchlists yet.</Empty>
        ) : (
          <div className="grid gap-3">
            {watchlists.map((item) => (
              <div key={item.id} className="rounded-xl bg-panel-2 px-3 py-3">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <p className="font-medium">{item.name}</p>
                  <Button variant="ghost" onClick={() => void sync(item.id)} disabled={syncing === item.id}>
                    {syncing === item.id ? "Syncing…" : "Sync 1D"}
                  </Button>
                </div>
                <div className="mt-2 flex flex-wrap gap-2">
                  {item.symbols.map((symbol) => (
                    <Badge key={symbol}>{symbol}</Badge>
                  ))}
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </>
  );
}
