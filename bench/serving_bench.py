#!/usr/bin/env python3
"""Benchmark any OpenAI-compatible chat server (llama.cpp, vLLM, ...). Standard library only.

    python serving_bench.py run --base-url http://localhost:8080/v1 --model m --label q4_k_m --out r.json
    python serving_bench.py report results/*.json > RESULTS.md

`run` measures speed by concurrency plus exact-match accuracy on tasks.jsonl, and stores every
request in the JSON. `report` only aggregates that JSON, so the tables can always be regenerated.
Run each label several times, alternating labels, so slow drift on a shared machine hits all alike.
"""

import argparse
import json
import math
import os
import platform
import re
import statistics
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROMPT = (
    "[request {nonce}] You are helping a new engineer. Explain, step by step and in plain language, how a web "
    "request travels from a browser to a server and back. Cover DNS lookup, opening the TCP connection, the TLS "
    "handshake, the HTTP request itself, how a load balancer picks a server, how the application reads from a "
    "database or a cache, and how the response is sent back and rendered. Keep going until every step is covered."
)


# ---------------------------------------------------------------- measuring

def chat(base_url, model, prompt, max_tokens, fixed_length):
    """One streamed request. Times are seconds from just before the request is sent."""
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": max_tokens,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if fixed_length:
        # Same output length for every request and model, or a chattier quantization looks slower.
        body["ignore_eos"] = True
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {os.environ.get('BENCH_API_KEY', 'none')}"}
    request = urllib.request.Request(f"{base_url}/chat/completions", json.dumps(body).encode(), headers)
    start = time.perf_counter()
    first = last = tokens = None
    text = ""
    with urllib.request.urlopen(request, timeout=600) as response:
        for line in response:
            if not line.startswith(b"data: ") or line.strip() == b"data: [DONE]":
                continue
            chunk = json.loads(line[6:])
            if chunk.get("usage"):
                tokens = chunk["usage"]["completion_tokens"]
            for choice in chunk.get("choices", []):
                last = time.perf_counter() - start
                if piece := choice["delta"].get("content"):
                    text += piece
                    first = first or last
    if first is None or tokens is None:
        raise RuntimeError("the server streamed no content or no usage")
    return {"ttft_s": round(first, 6), "latency_s": round(last, 6), "tokens": tokens, "text": text}


def load_level(base_url, model, concurrency, requests, max_tokens):
    """Closed loop: `concurrency` clients, each sending its next request when the last one ends."""
    results, errors, lock = [], [], threading.Lock()

    def one(_):
        # The nonce comes first so that no request can reuse another one's cached prefix.
        prompt = PROMPT.format(nonce=uuid.uuid4().hex)
        try:
            result = chat(base_url, model, prompt, max_tokens, fixed_length=True)
            del result["text"]
            with lock:
                results.append(result)
        except Exception as exc:
            with lock:
                errors.append(f"{type(exc).__name__}: {exc}")

    start = time.perf_counter()
    with ThreadPoolExecutor(concurrency) as pool:
        list(pool.map(one, range(requests)))
    return {"concurrency": concurrency, "wall_s": time.perf_counter() - start, "requests": results, "errors": errors}


def normalize(text):
    return " ".join(text.lower().split()).strip(" .\"'`")


def quality(base_url, model, tasks_path):
    rows = [json.loads(line) for line in Path(tasks_path).read_text().splitlines() if line.strip()]
    results = []
    for i, row in enumerate(rows):
        output = chat(base_url, model, row["input"], 32, fixed_length=False)["text"]
        results.append(
            {"task": i, "category": row["tags"]["category"], "output": output,
             "correct": normalize(output) == normalize(row["expected_output"])}
        )
    return results


def hardware():
    def first_match(path, pattern):
        try:
            found = re.search(pattern, Path(path).read_text())
            return found.group(1).strip() if found else None
        except OSError:
            return None

    info = {
        "cpu": first_match("/proc/cpuinfo", r"model name\s*:\s*(.+)") or platform.processor(),
        "logical_cpus": os.cpu_count(),
        "mem_total_kb": first_match("/proc/meminfo", r"MemTotal:\s*(\d+)"),
    }
    try:
        query = ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"]
        info["gpu"] = subprocess.run(query, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        info["gpu"] = None
    return info


def run(args):
    chat(args.base_url, args.model, "Say hi.", 8, fixed_length=True)  # warm-up: page in the weights
    levels = []
    for concurrency in args.concurrency:
        level = load_level(args.base_url, args.model, concurrency, args.requests, args.max_tokens)
        levels.append(level)
        print(f"{args.label} c={concurrency}: {len(level['requests'])} ok, {len(level['errors'])} failed, {level['wall_s']:.1f}s", file=sys.stderr)
    env = os.environ
    result = {
        "label": args.label,
        "model": args.model,
        "repeat": args.repeat,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "run_url": f"{env['GITHUB_SERVER_URL']}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}" if "GITHUB_RUN_ID" in env else None,
        "max_tokens": args.max_tokens,
        "meta": dict(item.split("=", 1) for item in args.meta),
        "hardware": hardware(),
        "levels": levels,
        "quality": quality(args.base_url, args.model, args.tasks),
    }
    Path(args.out).write_text(json.dumps(result) + "\n")
    errors = [e for level in levels for e in level["errors"]]
    if errors:
        sys.exit(f"{len(errors)} requests failed, first: {errors[0]}")


# ---------------------------------------------------------------- reporting

def percentile(values, q):
    """Nearest rank: always a latency that was really observed."""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def mcnemar_p(only_a, only_b):
    """Exact two-sided McNemar test on the tasks where exactly one of the two was correct."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, k) for k in range(min(only_a, only_b) + 1)) / 2**n)


def span_of(values, fmt):
    return f"{statistics.median(values):{fmt}} ({min(values):{fmt}}–{max(values):{fmt}})"


def report(args):
    runs = [json.loads(Path(p).read_text()) for p in args.files]
    by_label = {}
    for r in sorted(runs, key=lambda r: r["repeat"]):
        by_label.setdefault(r["label"], []).append(r)
    labels = sorted(by_label, key=lambda label: (label != args.reference, label))
    if args.reference not in by_label:
        sys.exit(f"no results for the reference label {args.reference!r}")

    out = ["# Serving benchmark results", "", "Generated by `serving_bench.py report` from the raw JSON files. Do not edit by hand.", ""]
    for url in sorted({r["run_url"] or "local run" for r in runs}):
        out.append(f"- Run: {url}")
    for hw in sorted({json.dumps(r["hardware"], sort_keys=True) for r in runs}):
        hw = json.loads(hw)
        out.append(f"- Hardware: {hw['cpu']}, {hw['logical_cpus']} logical CPUs, {int(hw['mem_total_kb'] or 0) / 1024**2:.1f} GiB RAM, GPU: {hw['gpu'] or 'none'}")
    for key in sorted({k for r in runs for k in r["meta"]}):
        per_label = {label: by_label[label][0]["meta"].get(key) for label in labels}
        shared = len(set(per_label.values())) == 1
        out.append(f"- {key}: " + (f"{per_label[labels[0]]}" if shared else ", ".join(f"{k} = {v}" for k, v in per_label.items())))
    out.append(f"- Repeats per label: {', '.join(f'{label} {len(by_label[label])}' for label in labels)}; output fixed at {runs[0]['max_tokens']} tokens per request")

    out += ["", "## Speed", "",
            "Throughput and decode speed: median over repeats (min–max). Latencies: percentiles over all requests of all repeats.", "",
            "| Label | Concurrency | Requests | Total tokens/s | Decode tokens/s per request | TTFT p50 ms | TTFT p95 ms | Latency p50 s | Latency p95 s |",
            "|---|---|---|---|---|---|---|---|---|"]
    for label in labels:
        for i, level in enumerate(by_label[label][0]["levels"]):
            levels = [r["levels"][i] for r in by_label[label]]
            requests = [q for lv in levels for q in lv["requests"]]
            total = [sum(q["tokens"] for q in lv["requests"]) / lv["wall_s"] for lv in levels]
            decode = [statistics.median((q["tokens"] - 1) / (q["latency_s"] - q["ttft_s"]) for q in lv["requests"]) for lv in levels]
            ttft, latency = ([q[k] for q in requests] for k in ("ttft_s", "latency_s"))
            out.append(
                f"| {label} | {level['concurrency']} | {len(requests)} | {span_of(total, '.1f')} | {span_of(decode, '.1f')} "
                f"| {percentile(ttft, .5) * 1000:.0f} | {percentile(ttft, .95) * 1000:.0f} | {percentile(latency, .5):.2f} | {percentile(latency, .95):.2f} |"
            )

    # A task counts as solved if most repeats solved it.
    solved = {
        label: [statistics.mean(r["quality"][t]["correct"] for r in rs) > 0.5 for t in range(len(rs[0]["quality"]))]
        for label, rs in by_label.items()
    }
    reference = solved[args.reference]
    n = len(reference)
    out += ["", "## Quality", "",
            f"Exact match on {n} short tasks at temperature 0. The p-value is an exact McNemar test against `{args.reference}` on the tasks where the two disagree.", "",
            f"| Label | Solved | Accuracy | Delta vs {args.reference} | Only {args.reference} solved | Only this solved | p | Tasks that changed between repeats |",
            "|---|---|---|---|---|---|---|---|"]
    for label in labels:
        mine = solved[label]
        lost = sum(a and not b for a, b in zip(reference, mine))
        gained = sum(b and not a for a, b in zip(reference, mine))
        unstable = sum(len({r["quality"][t]["correct"] for r in by_label[label]}) > 1 for t in range(n))
        delta = "–" if label == args.reference else f"{100 * (sum(mine) - sum(reference)) / n:+.1f} pp"
        p = "–" if label == args.reference else f"{mcnemar_p(lost, gained):.3f}"
        out.append(f"| {label} | {sum(mine)}/{n} | {100 * sum(mine) / n:.1f}% | {delta} | {lost} | {gained} | {p} | {unstable} |")

    categories = sorted({q["category"] for q in by_label[args.reference][0]["quality"]})
    out += ["", "Solved by category:", "", "| Label | " + " | ".join(categories) + " |", "|---" * (len(categories) + 1) + "|"]
    category_of = [q["category"] for q in by_label[args.reference][0]["quality"]]
    for label in labels:
        cells = [f"{sum(s for s, c in zip(solved[label], category_of) if c == cat)}/{category_of.count(cat)}" for cat in categories]
        out.append(f"| {label} | " + " | ".join(cells) + " |")
    print("\n".join(out))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(required=True)
    p = commands.add_parser("run")
    p.add_argument("--base-url", required=True, help="including /v1")
    p.add_argument("--model", required=True)
    p.add_argument("--label", required=True, help="what is being compared, e.g. the quantization")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--concurrency", type=lambda s: [int(x) for x in s.split(",")], default=[1, 2, 4, 8])
    p.add_argument("--requests", type=int, default=24, help="per concurrency level")
    p.add_argument("--max-tokens", type=int, default=64)
    p.add_argument("--tasks", default=Path(__file__).with_name("tasks.jsonl"))
    p.add_argument("--meta", nargs="*", default=[], metavar="KEY=VALUE")
    p.add_argument("--out", required=True)
    p.set_defaults(func=run)
    p = commands.add_parser("report")
    p.add_argument("files", nargs="+")
    p.add_argument("--reference", default="fp16")
    p.set_defaults(func=report)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
