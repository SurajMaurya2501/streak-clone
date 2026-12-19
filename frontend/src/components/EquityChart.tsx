"use client";

import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { EquityPoint } from "@/lib/types";
import { inr } from "@/lib/format";

export function EquityChart({ points }: { points: EquityPoint[] }) {
  if (!points.length) return <p className="text-sm text-muted">Run a backtest to see the equity curve.</p>;
  return (
    <div className="h-64 w-full">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={points}>
          <defs>
            <linearGradient id="equityFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="5%" stopColor="#4f8cff" stopOpacity={0.4} />
              <stop offset="95%" stopColor="#4f8cff" stopOpacity={0} />
            </linearGradient>
          </defs>
          <XAxis dataKey="timestamp" hide />
          <YAxis
            width={72}
            tick={{ fill: "#93a0bb", fontSize: 11 }}
            tickFormatter={(value: number) => inr(value, 0)}
          />
          <Tooltip
            contentStyle={{ background: "#101826", border: "1px solid #243049", borderRadius: 12 }}
            formatter={(value) => [inr(Number(value ?? 0)), "Equity"]}
          />
          <Area type="monotone" dataKey="equity" stroke="#4f8cff" fill="url(#equityFill)" strokeWidth={2} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
