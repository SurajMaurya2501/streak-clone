"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { StrategyBuilder } from "@/components/StrategyBuilder";
import { Button, Card, ErrorBanner } from "@/components/ui";
import { api } from "@/lib/api";
import { emptyStrategy } from "@/lib/strategy";
import type { StrategyDefinition, StrategyRecord } from "@/lib/types";

export default function NewStrategyPage() {
  const router = useRouter();
  const [definition, setDefinition] = useState<StrategyDefinition>(emptyStrategy());
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function save() {
    setSaving(true);
    try {
      const created = await api<StrategyRecord>("/api/strategies", {
        method: "POST",
        body: JSON.stringify(definition),
      });
      router.push(`/strategies/${created.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save strategy");
    } finally {
      setSaving(false);
    }
  }

  return (
    <>
      <div>
        <h1 className="text-2xl font-semibold">New strategy</h1>
        <p className="mt-1 text-sm text-muted">Define entries, exits, and risk without writing code.</p>
      </div>
      <ErrorBanner message={error} />
      <Card>
        <StrategyBuilder value={definition} onChange={setDefinition} />
        <div className="mt-5">
          <Button onClick={() => void save()} disabled={saving}>
            {saving ? "Saving…" : "Save strategy"}
          </Button>
        </div>
      </Card>
    </>
  );
}
