"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Badge, Button, Card, Empty, ErrorBanner } from "@/components/ui";
import { api } from "@/lib/api";
import { when } from "@/lib/format";
import type { StrategyRecord, StrategyTemplate } from "@/lib/types";

export default function StrategiesPage() {
  const [strategies, setStrategies] = useState<StrategyRecord[]>([]);
  const [templates, setTemplates] = useState<StrategyTemplate[]>([]);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const [list, tmpl] = await Promise.all([
        api<{ strategies: StrategyRecord[] }>("/api/strategies"),
        api<{ templates: StrategyTemplate[] }>("/api/strategies/templates"),
      ]);
      setStrategies(list.strategies);
      setTemplates(tmpl.templates);
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load strategies");
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function remove(id: number) {
    if (!confirm("Delete this strategy?")) return;
    await api(`/api/strategies/${id}`, { method: "DELETE" });
    await load();
  }

  async function fromTemplate(template: StrategyTemplate) {
    const created = await api<StrategyRecord>("/api/strategies", {
      method: "POST",
      body: JSON.stringify({ ...template.definition, name: `${template.label} copy` }),
    });
    window.location.href = `/strategies/${created.id}`;
  }

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Strategies</h1>
          <p className="mt-1 text-sm text-muted">No-code entry and exit rules for NSE symbols.</p>
        </div>
        <Link href="/strategies/new">
          <Button>New strategy</Button>
        </Link>
      </div>
      <ErrorBanner message={error} />
      <Card title="Templates">
        <div className="grid gap-3 md:grid-cols-3">
          {templates.map((template) => (
            <button
              key={template.id}
              onClick={() => void fromTemplate(template)}
              className="rounded-xl border border-line bg-panel-2 p-3 text-left hover:border-accent/50"
            >
              <p className="font-medium">{template.label}</p>
              <p className="mt-1 text-xs text-muted">
                {template.definition.symbols.join(", ")} · {template.definition.timeframe}
              </p>
            </button>
          ))}
        </div>
      </Card>
      <Card title="Saved strategies">
        {strategies.length === 0 ? (
          <Empty>Create a strategy or start from a template.</Empty>
        ) : (
          <div className="grid gap-3">
            {strategies.map((item) => (
              <div key={item.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl bg-panel-2 px-3 py-3">
                <div>
                  <Link href={`/strategies/${item.id}`} className="font-medium hover:text-accent">
                    {item.name}
                  </Link>
                  <p className="text-xs text-muted">Updated {when(item.updated_at)}</p>
                </div>
                <div className="flex items-center gap-2">
                  <Badge>{item.definition.symbols.join(", ")}</Badge>
                  <Badge tone="accent">{item.definition.timeframe}</Badge>
                  <Link href={`/backtest?strategy=${item.id}`}>
                    <Button variant="ghost">Backtest</Button>
                  </Link>
                  <Button variant="danger" onClick={() => void remove(item.id)}>
                    Delete
                  </Button>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </>
  );
}
