"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { api } from "@/lib/api";

const STATUS_COLOR: Record<string, string> = {
  completed: "text-emerald-400",
  running: "text-amber-400",
  pending: "text-muted",
  failed: "text-red-400",
};

// Few on purpose: every judged metric calls the judge model again for each row, and all of
// them together exceed a free provider's rate limit after a row or two.
const DEFAULT_METRICS = ["exact_match", "f1", "answer_relevance"];

// json_validity only makes sense when the prompt asks for JSON, regex_match treats
// expected_output as the pattern, and semantic_similarity downloads an embedding model
// on first use.
const OPT_IN_METRICS = [
  "faithfulness",
  "hallucination",
  "context_precision",
  "context_recall",
  "context_entity_recall",
  "noise_robustness",
  "toxicity",
  "coherence",
  "conciseness",
  "semantic_similarity",
  "bleu",
  "rouge_l",
  "json_validity",
  "regex_match",
];

const AVAILABLE_METRICS = [...DEFAULT_METRICS, ...OPT_IN_METRICS];

export default function EvalsPage() {
  const queryClient = useQueryClient();
  const { data: runs, isLoading, error } = useQuery({ queryKey: ["eval-runs"], queryFn: api.evalRuns });
  const { data: datasets } = useQuery({ queryKey: ["datasets"], queryFn: api.datasets });
  const { data: prompts } = useQuery({ queryKey: ["prompts"], queryFn: api.prompts });

  const [name, setName] = useState("eval-run");
  const [datasetId, setDatasetId] = useState("");
  const [promptId, setPromptId] = useState("");
  const { data: defaultModel } = useQuery({ queryKey: ["default-model"], queryFn: api.defaultModel });
  const [editedModel, setTargetModel] = useState<string | null>(null);
  const targetModel = editedModel ?? defaultModel ?? "";
  const [metrics, setMetrics] = useState<string[]>(DEFAULT_METRICS);
  const [formError, setFormError] = useState<string | null>(null);

  const create = useMutation({
    mutationFn: () =>
      api.createEvalRun({ name, dataset_id: datasetId, prompt_template_id: promptId || undefined, target_model: targetModel, metrics }),
    onSuccess: () => {
      setFormError(null);
      queryClient.invalidateQueries({ queryKey: ["eval-runs"] });
    },
    onError: (e) => setFormError((e as Error).message),
  });

  if (isLoading) return <p>Loading eval runs...</p>;
  if (error) return <p className="text-red-400">Failed to load eval runs: {(error as Error).message}</p>;

  return (
    <div className="space-y-8">
      <h1 className="font-display text-3xl">Eval runs</h1>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!datasetId) {
            setFormError("Select a dataset");
            return;
          }
          create.mutate();
        }}
        className="space-y-3 rounded-lg border border-line p-4"
      >
        <div className="flex flex-wrap gap-3">
          <input
            placeholder="Run name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="rounded-lg border border-line bg-raised px-3 py-2"
          />
          <select
            value={datasetId}
            onChange={(e) => setDatasetId(e.target.value)}
            required
            className="rounded-lg border border-line bg-raised px-3 py-2"
          >
            <option value="">Select dataset...</option>
            {datasets?.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name} (v{d.version}, {d.row_count} rows)
              </option>
            ))}
          </select>
          <select
            value={promptId}
            onChange={(e) => setPromptId(e.target.value)}
            className="rounded-lg border border-line bg-raised px-3 py-2"
          >
            <option value="">No prompt template</option>
            {prompts?.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} v{p.version}
              </option>
            ))}
          </select>
          <input
            placeholder="Target model"
            required
            value={targetModel}
            onChange={(e) => setTargetModel(e.target.value)}
            className="rounded-lg border border-line bg-raised px-3 py-2"
          />
        </div>
        <div className="flex flex-wrap gap-3 text-sm">
          {AVAILABLE_METRICS.map((m) => (
            <label key={m} className="flex items-center gap-1">
              <input
                type="checkbox"
                checked={metrics.includes(m)}
                onChange={(e) => setMetrics(e.target.checked ? [...metrics, m] : metrics.filter((x) => x !== m))}
              />
              {m}
            </label>
          ))}
        </div>
        <p className="text-xs text-muted">
          The 7 trajectory_* metrics are not listed: they score an agent trajectory JSON, and this form scores the target model&apos;s plain
          completion.
        </p>
        <button
          disabled={create.isPending}
          type="submit"
          className="rounded-lg bg-accent text-ground hover:bg-accent/85 disabled:opacity-50 px-4 py-2 text-sm font-medium"
        >
          {create.isPending ? "Starting..." : "Run eval"}
        </button>
        {formError && <p className="text-red-400 text-sm">{formError}</p>}
      </form>

      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-muted border-b border-line">
              <th className="py-2">Name</th>
              <th>Status</th>
              <th>Target model</th>
              <th>Rows</th>
              <th>Avg scores</th>
              <th>Cost</th>
            </tr>
          </thead>
          <tbody>
            {runs?.map((r) => (
              <tr key={r.id} className="border-b border-line/60">
                <td className="py-2">
                  <Link href={`/evals/${r.id}`} className="underline">
                    {r.name}
                  </Link>
                </td>
                <td className={STATUS_COLOR[r.status] || ""}>{r.status}</td>
                <td>{r.target_model}</td>
                <td>{r.summary.row_count ?? "-"}</td>
                <td>
                  {r.summary.avg_scores
                    ? Object.entries(r.summary.avg_scores).map(([k, v]) => (
                        <div key={k} className="flex items-center gap-3 py-0.5 text-xs">
                          <span className="w-32 truncate text-muted">{k}</span>
                          <span className="h-1.5 w-20 rounded-full bg-line">
                            <span
                              className="block h-full rounded-full bg-accent"
                              style={{ width: `${Math.min(Math.max(v, 0), 1) * 100}%` }}
                            />
                          </span>
                          {v.toFixed(2)}
                        </div>
                      ))
                    : "-"}
                </td>
                <td>{r.summary.total_cost_usd != null ? `$${r.summary.total_cost_usd.toFixed(4)}` : "-"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
