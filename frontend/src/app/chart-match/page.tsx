"use client";

import { useEffect, useMemo, useState } from "react";
import { Button, Card, Empty, ErrorBanner, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";
import type { ChartMatchConfig, ChartMatchIndexStats, ChartMatchQueryResponse } from "@/lib/types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "";

type QueryHistoryRow = {
  id: number;
  file_name: string;
  top_k: number;
  min_score: number;
  created_at: string;
};

const EMPTY_CONFIG: ChartMatchConfig = {
  root_path: "",
  recursive: true,
  local_only: true,
  max_candidates: 50000,
};

export default function ChartMatchPage() {
  const [config, setConfig] = useState<ChartMatchConfig>(EMPTY_CONFIG);
  const [history, setHistory] = useState<QueryHistoryRow[]>([]);
  const [indexStats, setIndexStats] = useState<ChartMatchIndexStats | null>(null);
  const [result, setResult] = useState<ChartMatchQueryResponse | null>(null);
  const [topK, setTopK] = useState("5");
  const [minScore, setMinScore] = useState("0.55");
  const [error, setError] = useState<string | null>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [file, setFile] = useState<File | null>(null);

  async function loadMeta() {
    const [cfg, hist] = await Promise.all([
      api<ChartMatchConfig>("/api/chart-match/config"),
      api<{ queries: QueryHistoryRow[] }>("/api/chart-match/history?limit=15"),
    ]);
    setConfig(cfg);
    setHistory(hist.queries);
    if (cfg.indexed_file_count !== undefined) {
      setIndexStats((prev) => {
        if (prev && prev.total_indexed === cfg.indexed_file_count) return prev;
        return {
          total_indexed: cfg.indexed_file_count ?? 0,
          added: 0,
          updated: 0,
          removed: 0,
          skipped: 0,
          is_index_ready: !!cfg.is_index_ready,
          indexed_file_count: cfg.indexed_file_count ?? 0,
          indexed_at: cfg.indexed_at ?? null,
        };
      });
    }
  }

  useEffect(() => {
    void loadMeta().catch((err: unknown) => setError(err instanceof Error ? err.message : "Failed to load chart-match config"));
  }, []);

  const previewRows = useMemo(() => result?.matches ?? [], [result]);

  async function saveConfig() {
    setBusy(true);
    setError(null);
    try {
      const payload = await api<ChartMatchConfig>("/api/chart-match/config", {
        method: "POST",
        body: JSON.stringify(config),
      });
      setConfig(payload);
      setStatus("Folder configuration saved. Index is now outdated - rebuild before querying.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save configuration");
    } finally {
      setBusy(false);
    }
  }

  async function buildIndex(rebuild: boolean) {
    setBusy(true);
    setError(null);
    setStatus(rebuild ? "Rebuilding image index…" : "Refreshing image index…");
    try {
      const payload = await api<{ stats: ChartMatchIndexStats }>("/api/chart-match/index", {
        method: "POST",
        body: JSON.stringify({ rebuild }),
      });
      setIndexStats(payload.stats);
      setStatus(`Index ready: ${payload.stats.total_indexed} image(s). Added ${payload.stats.added}, updated ${payload.stats.updated}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to build index");
      setStatus(null);
    } finally {
      setBusy(false);
    }
  }

  async function importFolder(files: FileList | null) {
    if (!files || files.length === 0) return;
    const form = new FormData();
    for (const file of Array.from(files)) {
      const rel = (file as File & { webkitRelativePath?: string }).webkitRelativePath || file.name;
      form.append("files", file, rel);
    }
    setBusy(true);
    setError(null);
    setStatus("Importing selected folder…");
    try {
      const payload = await api<{ root_path: string; imported: number; skipped: number }>("/api/chart-match/import-folder", {
        method: "POST",
        body: form,
      });
      await loadMeta();
      setStatus(`Imported ${payload.imported} image(s) to local index folder. Skipped ${payload.skipped}. Rebuild index before querying.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to import folder");
      setStatus(null);
    } finally {
      setBusy(false);
    }
  }

  async function runQuery() {
    if (!file) {
      setError("Select a chart image first.");
      return;
    }
    const form = new FormData();
    form.append("image", file);
    form.append("top_k", String(Number(topK) || 5));
    form.append("min_score", String(Number(minScore) || 0.55));
    setBusy(true);
    setError(null);
    setStatus("Finding closest chart matches…");
    try {
      const payload = await api<ChartMatchQueryResponse>("/api/chart-match/query", {
        method: "POST",
        body: form,
      });
      setResult(payload);
      await loadMeta();
      setStatus(payload.message ?? `${payload.matches.length} match(es) returned from ${payload.indexed_images} indexed image(s).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to query chart matches");
      setStatus(null);
    } finally {
      setBusy(false);
    }
  }

  async function saveAndRebuild() {
    setBusy(true);
    setError(null);
    try {
      const payload = await api<ChartMatchConfig>("/api/chart-match/config", {
        method: "POST",
        body: JSON.stringify(config),
      });
      setConfig(payload);
      const indexed = await api<{ stats: ChartMatchIndexStats }>("/api/chart-match/index", {
        method: "POST",
        body: JSON.stringify({ rebuild: true }),
      });
      setIndexStats(indexed.stats);
      await loadMeta();
      setStatus(`Folder saved and index rebuilt (${indexed.stats.total_indexed} image(s)).`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save and rebuild");
      setStatus(null);
    } finally {
      setBusy(false);
    }
  }

  const indexReady = !!config.is_index_ready && (config.indexed_file_count ?? 0) > 0;

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold">Chart image retrieval</h1>
        <p className="mt-1 text-sm text-muted">
          Assign a folder containing your chart screenshots, build an index, then upload a chart to find the closest historical matches.
        </p>
      </div>
      <ErrorBanner message={error} />
      {status ? <p className="text-sm text-muted">{status}</p> : null}

      <Card title="1) Folder assignment">
        <div className="grid gap-3 md:grid-cols-2">
          <Field label="Root folder path (absolute)">
            <Input
              placeholder="C:\\Users\\Suraj\\Pictures\\TradeCharts"
              value={config.root_path}
              onChange={(event) => setConfig({ ...config, root_path: event.target.value })}
            />
          </Field>
          <Field label="Max files to index">
            <Input
              type="number"
              min={100}
              max={500000}
              value={String(config.max_candidates)}
              onChange={(event) => setConfig({ ...config, max_candidates: Number(event.target.value) || 50000 })}
            />
          </Field>
          <Field label="Or pick folder from browser">
            <input
              type="file"
              multiple
              disabled={busy}
              {...({ webkitdirectory: "", directory: "" } as Record<string, string>)}
              className="w-full rounded-xl border border-line bg-panel-2 px-3 py-2 text-sm outline-none ring-accent/40 focus:ring-2"
              onChange={(event) => void importFolder(event.target.files)}
            />
          </Field>
        </div>
        <div className="mt-3 flex flex-wrap items-center gap-4 text-sm text-muted">
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              checked={config.recursive}
              onChange={(event) => setConfig({ ...config, recursive: event.target.checked })}
            />
            Scan subfolders recursively
          </label>
          <label className="inline-flex items-center gap-2">
            <input
              type="checkbox"
              checked={config.local_only}
              onChange={(event) => setConfig({ ...config, local_only: event.target.checked })}
            />
            Local-only path restrictions
          </label>
        </div>
        <div className="mt-4 flex flex-wrap gap-2">
          <Button disabled={busy} onClick={() => void saveConfig()}>
            Save folder
          </Button>
          <Button variant="success" disabled={busy} onClick={() => void saveAndRebuild()}>
            Save + Rebuild index
          </Button>
          <Button variant="ghost" disabled={busy} onClick={() => void buildIndex(false)}>
            Refresh index
          </Button>
          <Button variant="ghost" disabled={busy} onClick={() => void buildIndex(true)}>
            Rebuild index
          </Button>
        </div>
      </Card>

      <Card title="2) Query by chart image">
        <p className="mb-3 text-xs text-muted">
          Index status:{" "}
          {indexReady ? (
            <span className="text-up">Ready ({config.indexed_file_count} files indexed)</span>
          ) : (
            <span className="text-down">Outdated / empty - rebuild index before querying</span>
          )}{" "}
          · Indexed source: {config.indexed_root_path ?? "not indexed yet"}
        </p>
        <div className="grid gap-3 md:grid-cols-3">
          <Field label="Upload chart screenshot">
            <Input type="file" accept=".png,.jpg,.jpeg,.webp" onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
          </Field>
          <Field label="Top matches (K)">
            <Input type="number" min={1} max={50} value={topK} onChange={(event) => setTopK(event.target.value)} />
          </Field>
          <Field label="Minimum score (0..1)">
            <Input type="number" min={0} max={1} step="0.01" value={minScore} onChange={(event) => setMinScore(event.target.value)} />
          </Field>
        </div>
        <div className="mt-4">
          <Button disabled={busy || !indexReady} onClick={() => void runQuery()}>
            Find closest match
          </Button>
        </div>
      </Card>

      <div className="grid gap-4 lg:grid-cols-2">
        <Card title="Index stats">
          {!indexStats ? (
            <Empty>Build or refresh the index to see stats.</Empty>
          ) : (
            <div className="grid gap-2 text-sm">
              <p>Total indexed: {indexStats.total_indexed}</p>
              <p>Added: {indexStats.added}</p>
              <p>Updated: {indexStats.updated}</p>
              <p>Removed: {indexStats.removed}</p>
              <p>Skipped unchanged: {indexStats.skipped}</p>
            </div>
          )}
        </Card>
        <Card title="Recent query history">
          {history.length === 0 ? (
            <Empty>No query history yet.</Empty>
          ) : (
            <ul className="grid gap-2 text-sm">
              {history.map((row) => (
                <li key={row.id} className="rounded-xl bg-panel-2 px-3 py-2">
                  <p className="font-medium">{row.file_name}</p>
                  <p className="text-xs text-muted">
                    top_k={row.top_k} min_score={row.min_score} · {new Date(row.created_at).toLocaleString()}
                  </p>
                </li>
              ))}
            </ul>
          )}
        </Card>
      </div>

      <Card title="Query results">
        {!result || previewRows.length === 0 ? (
          <Empty>No matches yet. Upload a query chart image and run search.</Empty>
        ) : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {previewRows.map((row) => (
              <div key={`${row.image_id ?? row.file_path}`} className="rounded-xl border border-line bg-panel-2 p-2">
                {row.image_id ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img
                    src={`${API_BASE}/api/chart-match/image/${row.image_id}`}
                    alt={row.file_name}
                    className="h-36 w-full rounded-lg object-cover"
                  />
                ) : null}
                <div className="mt-2 space-y-1 text-xs">
                  <p className="font-medium">{row.file_name}</p>
                  <p className="text-muted">score: {row.score.toFixed(4)} · distance: {row.distance.toFixed(4)}</p>
                  <p className="truncate text-muted">{row.file_path}</p>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </>
  );
}
