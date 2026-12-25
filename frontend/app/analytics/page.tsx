"use client";

import { useQuery } from "@tanstack/react-query";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Stat } from "@/components/Stat";
import { api } from "@/lib/api";

export default function AnalyticsPage() {
  const { data: cost, isLoading: costLoading, error: costError } = useQuery({ queryKey: ["analytics-cost"], queryFn: api.costAnalytics });
  const {
    data: latency,
    isLoading: latencyLoading,
    error: latencyError,
  } = useQuery({ queryKey: ["analytics-latency"], queryFn: api.latencyAnalytics });

  if (costLoading || latencyLoading) return <p>Loading analytics...</p>;
  if (costError || latencyError)
    return <p className="text-red-400">Failed to load analytics: {((costError ?? latencyError) as Error).message}</p>;

  const costByDay = Object.entries(cost?.by_day ?? {}).map(([day, usd]) => ({ day, usd }));
  const costByModel = Object.entries(cost?.by_model ?? {}).map(([model, usd]) => ({ model, usd }));
  const latencyByModel = Object.entries(latency?.by_model ?? {}).map(([model, v]) => ({ model, ...v }));

  return (
    <div className="space-y-6">
      <h1 className="font-display text-3xl">Cost and latency</h1>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Stat label="Total cost" value={`$${cost?.total_usd.toFixed(4) ?? "0"}`} />
        <Stat label="Projected monthly cost" value={`$${cost?.projected_monthly_usd.toFixed(2) ?? "0"}`} />
        <Stat label="Models tracked" value={costByModel.length} />
      </div>

      <section className="space-y-4 rounded-xl border border-line bg-raised p-5">
        <h2 className="font-display text-lg">Daily cost trend</h2>
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={costByDay}>
              <CartesianGrid vertical={false} stroke="#1E2A2B" />
              <XAxis dataKey="day" stroke="#94A3A0" fontSize={12} />
              <YAxis stroke="#94A3A0" fontSize={12} />
              <Tooltip cursor={{ fill: "#1E2A2B" }} contentStyle={{ background: "#10171A", border: "1px solid #1E2A2B" }} />
              <Line type="monotone" dataKey="usd" stroke="#5EEAD4" strokeWidth={2} dot={costByDay.length < 3} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section className="space-y-4 rounded-xl border border-line bg-raised p-5">
        <h2 className="font-display text-lg">Cost by model</h2>
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={costByModel}>
              <CartesianGrid vertical={false} stroke="#1E2A2B" />
              <XAxis dataKey="model" stroke="#94A3A0" fontSize={12} />
              <YAxis stroke="#94A3A0" fontSize={12} />
              <Tooltip cursor={{ fill: "#1E2A2B" }} contentStyle={{ background: "#10171A", border: "1px solid #1E2A2B" }} />
              <Bar maxBarSize={56} radius={[4, 4, 0, 0]} dataKey="usd" fill="#5EEAD4" />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>

      <section className="space-y-4 rounded-xl border border-line bg-raised p-5">
        <h2 className="font-display text-lg">Latency by model (ms)</h2>
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={latencyByModel}>
              <CartesianGrid vertical={false} stroke="#1E2A2B" />
              <XAxis dataKey="model" stroke="#94A3A0" fontSize={12} />
              <YAxis stroke="#94A3A0" fontSize={12} />
              <Tooltip cursor={{ fill: "#1E2A2B" }} contentStyle={{ background: "#10171A", border: "1px solid #1E2A2B" }} />
              <Bar maxBarSize={56} radius={[4, 4, 0, 0]} dataKey="p50" fill="#2F7F76" name="p50" />
              <Bar maxBarSize={56} radius={[4, 4, 0, 0]} dataKey="p95" fill="#5EEAD4" name="p95" />
              <Bar maxBarSize={56} radius={[4, 4, 0, 0]} dataKey="p99" fill="#FBBF24" name="p99" />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </section>
    </div>
  );
}
