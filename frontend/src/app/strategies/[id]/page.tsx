"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { StrategyBuilder } from "@/components/StrategyBuilder";
import { Button, Card, ErrorBanner } from "@/components/ui";
import { api } from "@/lib/api";
import type { StrategyDefinition, StrategyRecord } from "@/lib/types";

export default function EditStrategyPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const [record, setRecord] = useState<StrategyRecord | null>(null);
  const [definition, setDefinition] = useState<StrategyDefinition | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    void api<StrategyRecord>(`/api/strategies/${params.id}`)
      .then((data) => {
        setRecord(data);
        setDefinition(data.definition);
      })
      .catch((err: unknown) => setError(err instanceof Error ? err.message : "Strategy not found"));
  }, [params.id]);

  async function save() {
    if (!definition) return;
    setSaving(true);
    try {
      const updated = await api<StrategyRecord>(`/api/strategies/${params.id}`, {
        method: "PUT",
        body: JSON.stringify(definition),
      });
      setRecord(updated);
      setDefinition(updated.definition);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not update strategy");
    } finally {
      setSaving(false);
    }
  }

  async function deploy() {
    try {
      await api("/api/paper/deploy", {
        method: "POST",
        body: JSON.stringify({ strategy_id: Number(params.id) }),
      });
      router.push("/paper");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Deploy failed");
    }
  }

  if (!definition) {
    return (
      <>
        <h1 className="text-2xl font-semibold">Strategy</h1>
        <ErrorBanner message={error} />
      </>
    );
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">{record?.name ?? "Strategy"}</h1>
          <p className="mt-1 text-sm text-muted">Edit rules, backtest, or deploy to paper trading.</p>
        </div>
        <div className="flex gap-2">
          <Link href={`/backtest?strategy=${params.id}`}>
            <Button variant="ghost">Backtest</Button>
          </Link>
          <Button variant="success" onClick={() => void deploy()}>
            Deploy
          </Button>
        </div>
      </div>
      <ErrorBanner message={error} />
      <Card>
        <StrategyBuilder value={definition} onChange={setDefinition} />
        <div className="mt-5">
          <Button onClick={() => void save()} disabled={saving}>
            {saving ? "Saving…" : "Save changes"}
          </Button>
        </div>
      </Card>
    </>
  );
}
