"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { Area, AreaChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Stat } from "@/components/Stat";
import { api } from "@/lib/api";
import { formatMs } from "@/lib/format";

export default function Home() {
  const { data: traces, isLoading: tracesLoading } = useQuery({ queryKey: ["traces", "__all__"], queryFn: () => api.traces({}) });
  const { data: stats, isLoading: statsLoading } = useQuery({ queryKey: ["trace-stats"], queryFn: api.traceStats });
  const { data: cost, error: costError } = useQuery({ queryKey: ["analytics-cost"], queryFn: api.costAnalytics });
  const { data: runs, error: runsError } = useQuery({ queryKey: ["eval-runs"], queryFn: api.evalRuns });

  if (tracesLoading || statsLoading) return <p>Loading overview...</p>;

  const now = Date.now();
  const day = 24 * 60 * 60 * 1000;
  const today = (traces ?? []).filter((t) => now - new Date(t.created_at).getTime() < day);
  const week = (traces ?? []).filter((t) => now - new Date(t.created_at).getTime() < 7 * day);
  const errorRate = traces?.length ? (traces.filter((t) => t.error).length / traces.length) * 100 : 0;

  const modelCounts = new Map<string, number>();
  for (const t of traces ?? []) modelCounts.set(t.model, (modelCounts.get(t.model) ?? 0) + 1);
  const topModels = [...modelCounts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5);

  const costTrend = Object.entries(cost?.by_day ?? {}).map(([day, usd]) => ({ day, usd }));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="font-display text-3xl">Overview</h1>
        <p className="mt-2 text-muted">What your LLM calls cost, how fast they are, and how often they fail.</p>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        <Stat label="Traces today" value={today.length} />
        <Stat label="Traces this week" value={week.length} />
        <Stat label="Error rate" value={`${errorRate.toFixed(1)}%`} />
        <Stat label="p95 latency" value={formatMs(stats?.p95_latency_ms ?? 0)} />
      </div>

      <section className="rounded-xl border border-line bg-raised p-5">
        <div className="mb-4 flex items-baseline justify-between gap-4">
          <h2 className="font-display text-lg">Cost per day</h2>
          <Link href="/analytics" className="text-sm text-accent hover:underline">
            Cost and latency in detail
          </Link>
        </div>
        {!cost ? (
          <p className="text-sm text-muted">{costError ? "Could not load the cost per day." : "Loading..."}</p>
        ) : costTrend.length === 0 ? (
          <p className="text-sm text-muted">No calls traced yet. Send one with the SDK and it shows up here.</p>
        ) : (
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={costTrend} margin={{ left: 0, right: 8, top: 8 }}>
                <XAxis dataKey="day" stroke="#94A3A0" fontSize={12} tickLine={false} axisLine={false} />
                <YAxis stroke="#94A3A0" fontSize={12} tickLine={false} axisLine={false} width={64} tickFormatter={(v) => `$${v}`} />
                <Tooltip
                  contentStyle={{ background: "#10171A", border: "1px solid #1E2A2B", borderRadius: 8 }}
                  formatter={(v) => [`$${Number(v).toFixed(4)}`, "Cost"]}
                />
                <Area
                  type="monotone"
                  dataKey="usd"
                  stroke="#5EEAD4"
                  strokeWidth={2}
                  fill="#5EEAD4"
                  fillOpacity={0.12}
                  dot={costTrend.length < 3}
                />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      <section className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="space-y-3 rounded-xl border border-line bg-raised p-5">
          <h2 className="font-display text-lg">Most used models</h2>
          <ul className="text-sm space-y-1">
            {topModels.map(([model, count]) => (
              <li key={model} className="py-2">
                <div className="flex justify-between">
                  <span>{model}</span>
                  <span className="tabular-nums text-muted">{count}</span>
                </div>
                <div className="mt-2 h-1.5 rounded-full bg-line">
                  <div className="h-full rounded-full bg-accent" style={{ width: `${(count / topModels[0][1]) * 100}%` }} />
                </div>
              </li>
            ))}
          </ul>
        </div>
        <div className="space-y-3 rounded-xl border border-line bg-raised p-5">
          <h2 className="font-display text-lg">Recent eval runs</h2>
          <ul className="text-sm space-y-1">
            {(runs ?? []).slice(0, 5).map((r) => (
              <li key={r.id} className="flex justify-between border-b border-line/60 py-2.5">
                <Link href={`/evals/${r.id}`} className="underline">
                  {r.name}
                </Link>
                <span className="text-muted">{r.status}</span>
              </li>
            ))}
            {!runs && <li className="text-muted">{runsError ? "Could not load eval runs." : "Loading..."}</li>}
            {runs?.length === 0 && <li className="text-muted">No eval runs yet.</li>}
          </ul>
        </div>
      </section>
    </div>
  );
}
