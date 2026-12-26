"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "next/navigation";
import { Stat } from "@/components/Stat";
import { api } from "@/lib/api";
import { formatMs } from "@/lib/format";
import { useEvalProgress } from "@/lib/sse";

export default function EvalRunDetailPage() {
  const params = useParams<{ id: string }>();
  const {
    data: run,
    isLoading,
    error,
  } = useQuery({
    queryKey: ["eval-run", params.id],
    queryFn: () => api.evalRun(params.id),
    refetchInterval: (query) => (query.state.data?.status === "running" || query.state.data?.status === "pending" ? 2000 : false),
  });
  const [expanded, setExpanded] = useState<string | null>(null);
  const progress = useEvalProgress(params.id, run?.status === "running" || run?.status === "pending");

  if (isLoading) return <p>Loading...</p>;
  if (error) return <p className="text-red-400">Failed to load run: {(error as Error).message}</p>;
  if (!run) return null;

  const totalRows = progress?.total_rows ?? run.total_rows;
  const completedRows = progress?.completed_rows ?? run.completed_rows;
  const failedRows = progress?.failed_rows ?? run.failed_rows;

  return (
    <div className="space-y-6">
      <h1 className="font-display text-3xl">{run.name}</h1>
      <p>
        Status: <span className="font-mono">{progress?.status ?? run.status}</span>
      </p>
      {(run.status === "running" || run.status === "pending") && totalRows > 0 && (
        <div className="space-y-1">
          <div className="h-2 w-full rounded-lg bg-line overflow-hidden">
            <div className="h-full bg-accent transition-all" style={{ width: `${((completedRows + failedRows) / totalRows) * 100}%` }} />
          </div>
          <div className="text-xs text-muted">
            {completedRows + failedRows} / {totalRows} rows ({failedRows} failed)
          </div>
        </div>
      )}
      {run.error && <p className="text-red-400">{run.error}</p>}

      {run.summary.avg_scores && (
        <div className="grid grid-cols-2 md:grid-cols-3 gap-4">
          {Object.entries(run.summary.avg_scores).map(([metric, score]) => (
            <Stat key={metric} label={metric} value={score.toFixed(3)} />
          ))}
        </div>
      )}

      <div className="text-sm text-muted">
        p50/p95/p99 latency: {formatMs(run.summary.p50_latency_ms ?? 0)} / {formatMs(run.summary.p95_latency_ms ?? 0)} /{" "}
        {formatMs(run.summary.p99_latency_ms ?? 0)} · total cost ${run.summary.total_cost_usd?.toFixed(4)}
      </div>

      {run.results.length > 0 && (
        <div className="space-y-3">
          <h2 className="font-display text-lg">Rows</h2>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="text-left text-muted border-b border-line">
                  <th className="py-2">#</th>
                  <th>Output</th>
                  <th>Scores</th>
                  <th>Latency</th>
                  <th>Cost</th>
                </tr>
              </thead>
              <tbody>
                {run.results.map((result, i) => (
                  <tr key={result.id} className="border-b border-line/60 align-top">
                    <td className="py-2 text-muted">{i + 1}</td>
                    <td className="max-w-sm whitespace-pre-wrap">{result.output}</td>
                    <td className="space-y-1">
                      <div className="flex flex-wrap gap-1">
                        {Object.entries(result.scores).map(([metric, score]) => {
                          // score_details is null on rows written before evaluators explained themselves.
                          const detail = result.score_details?.[metric];
                          const key = `${result.id}:${metric}`;
                          const chip = `${metric} ${score.toFixed(3)}`;
                          return detail ? (
                            <button
                              key={metric}
                              type="button"
                              onClick={() => setExpanded(expanded === key ? null : key)}
                              className="rounded-lg bg-line hover:bg-edge px-2 py-0.5 text-xs underline decoration-dotted"
                            >
                              {chip} {expanded === key ? "▾" : "▸"}
                            </button>
                          ) : (
                            <span key={metric} className="rounded-lg bg-line px-2 py-0.5 text-xs">
                              {chip}
                            </span>
                          );
                        })}
                      </div>
                      {Object.entries(result.score_details ?? {}).map(([metric, detail]) =>
                        expanded === `${result.id}:${metric}` ? (
                          <div key={metric} className="rounded-lg border border-line p-2 text-xs space-y-1">
                            {detail.reasoning && <p className="text-muted">{detail.reasoning}</p>}
                            {detail.evidence.length > 0 && <p className="text-muted">Evidence: steps {detail.evidence.join(", ")}</p>}
                          </div>
                        ) : null,
                      )}
                    </td>
                    <td>{result.latency_ms ? formatMs(result.latency_ms) : "–"}</td>
                    <td>${result.cost_usd.toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
