#!/usr/bin/env python3
"""End-to-end check of the kind deployment (run up.sh first). Standard library only.

Proves, by asserting on outcomes rather than on "the pods are up":
  1. an eval run completes against the self-hosted model,
  2. that run is one trace with spans from the API and the worker, and leaks no prompts,
  3. KEDA adds workers when jobs queue up, removes them afterwards, and no job is
     lost, not even those of a worker that is terminated while busy.
"""

import json
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

API, UI, JAEGER = "http://localhost:8000", "http://localhost:3000", "http://localhost:16686"
MODEL = "openai/qwen2.5-0.5b-instruct"  # LiteLLM's OpenAI-compatible provider, pointed at llama-server
JOB = "workers.tasks.run_eval_job"
QUEUED_RUNS = 40
OUT = Path("e2e-results")
REPO = Path(__file__).resolve().parents[2]


def http(method, url, body=None, token=None, headers=None):
    headers = {"Content-Type": "application/json", **(headers or {})}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, json.dumps(body).encode() if body is not None else None, headers, method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return response.read().decode()


def api(method, path, body=None, **kwargs):
    return json.loads(http(method, f"{API}/api{path}", body, **kwargs))


def kubectl(*args):
    return subprocess.run(["kubectl", "-n", "openeval", *args], check=True, capture_output=True, text=True).stdout


def wait_for(what, check, timeout, interval=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if result := check():
            return result
        time.sleep(interval)
    raise AssertionError(f"timed out after {timeout}s waiting for {what}")


def eval_run(token, dataset_id, **kwargs):
    body = {"name": "e2e", "dataset_id": dataset_id, "target_model": MODEL, "metrics": ["exact_match", "f1"]}
    return api("POST", "/evals", body, token=token, **kwargs)["id"]


def tags(items):
    return {t["key"]: t["value"] for t in items}


def check_eval(token, dataset_id, rows, trace_id):
    run_id = eval_run(token, dataset_id, headers={"traceparent": f"00-{trace_id}-{secrets.token_hex(8)}-01"})

    def finished():
        run = api("GET", f"/evals/{run_id}", token=token)
        return run if run["status"] in ("completed", "failed") else None

    run = wait_for("the eval run", finished, 300)
    for result in run["results"][:5]:
        print(f"   sample output: {result['output']!r} scores={result['scores']}")
    print(f"   {run['status']}, summary: {json.dumps(run['summary'])}")
    assert run["status"] == "completed" and run["failed_rows"] == 0, "eval run did not complete cleanly"
    assert run["completed_rows"] == rows
    # A small model gets some wrong. Near zero would mean a broken prompt template or server.
    assert run["summary"]["avg_scores"]["exact_match"] >= 0.3, "the model's answers look broken"
    return run["summary"]


def check_trace(trace_id, rows, prompts):
    def complete():
        try:
            trace = json.loads(http("GET", f"{JAEGER}/api/traces/{trace_id}"))["data"][0]
        except (urllib.error.HTTPError, IndexError, TypeError):
            return None
        # The run span ends last, so once it is there everything is.
        return trace if any(s["operationName"] == f"run {JOB}" for s in trace["spans"]) else None

    trace = wait_for("the trace to reach Jaeger", complete, 60)
    (OUT / "trace.json").write_text(json.dumps(trace, indent=1))
    service = {pid: p["serviceName"] for pid, p in trace["processes"].items()}
    by_id = {s["spanID"]: s for s in trace["spans"]}

    def parent(span):
        return by_id.get(next((r["spanID"] for r in span["references"] if r["refType"] == "CHILD_OF"), None))

    for span in sorted(trace["spans"], key=lambda s: s["startTime"])[:6]:
        print(f"   {service[span['processID']]:16} {span['operationName']:40} {span['duration'] / 1000:9.1f} ms")
    chats = [s for s in trace["spans"] if s["operationName"] == f"chat {MODEL}"]
    print(f"   ... {len(trace['spans'])} spans in total, {len(chats)} of them model calls")
    assert set(service.values()) == {"openeval-api", "openeval-worker"}, f"services in trace: {set(service.values())}"
    assert len(chats) == rows, "expected one model call span per dataset row"
    chain, span = [], chats[0]
    while span:
        chain.append((service[span["processID"]], span["operationName"]))
        span = parent(span)
    assert chain == [
        ("openeval-worker", f"chat {MODEL}"),
        ("openeval-worker", f"run {JOB}"),
        ("openeval-api", f"publish {JOB}"),
        ("openeval-api", "POST /api/evals"),
    ], f"unexpected span chain: {chain}"
    assert all(tags(s["tags"])["gen_ai.usage.output_tokens"] > 0 for s in chats)
    raw = json.dumps(trace)
    assert not any(json.dumps(p)[1:-1] in raw for p in prompts), "a prompt leaked into the trace"
    return {"trace_id": trace_id, "spans": len(trace["spans"]), "services": sorted(set(service.values()))}


def check_scaling(token, project_id, dataset_id):
    def workers():
        status = json.loads(kubectl("get", "deployment", "openeval-worker", "-o", "json"))["status"]
        return status.get("replicas", 0), status.get("readyReplicas", 0)

    def queued():
        return int(kubectl("exec", "redis-0", "--", "redis-cli", "llen", "evals"))

    wait_for("a single idle worker", lambda: workers() == (1, 1), 120)
    for _ in range(QUEUED_RUNS):
        eval_run(token, dataset_id)
    start, timeline, done_at, terminated = time.monotonic(), [], None, None
    while True:
        runs = [r for r in api("GET", f"/evals?project_id={project_id}", token=token) if r["dataset_id"] == dataset_id]
        finished = sum(r["status"] in ("completed", "failed") for r in runs)
        sample = (round(time.monotonic() - start), queued(), *workers(), finished)
        if not timeline or sample[1:] != timeline[-1][1:]:
            print("   t=%4ds  queue=%2d  workers=%d  ready=%d  finished=%d" % sample, flush=True)
        timeline.append(sample)
        if finished >= 3 and not terminated:
            # What a scale-down does to a pod, but reliably in the middle of a job.
            terminated = kubectl("get", "pods", "-l", "app=openeval-worker", "-o", "name").split()[0]
            kubectl("delete", terminated, "--wait=false")
            print(f"   terminated busy {terminated}")
        if finished == QUEUED_RUNS:
            done_at = done_at or sample[0]
            if sample[2] == 1:
                break
        assert sample[0] < 900, "jobs did not finish and scale down within 15 minutes"
        time.sleep(3)
    (OUT / "scaling.csv").write_text("seconds,queue_length,workers,ready_workers,finished_runs\n" + "".join(",".join(map(str, s)) + "\n" for s in timeline))

    peak = max(s[3] for s in timeline)
    # Traces also tell which pod ran each job, so "more pods" can be checked to mean "more capacity".
    now = datetime.now(timezone.utc)
    query = {
        "query.service_name": "openeval-worker",
        "query.operation_name": f"run {JOB}",
        "query.start_time_min": (now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "query.start_time_max": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "query.num_traces": 200,
    }
    found = json.loads(http("GET", f"{JAEGER}/api/v3/traces?{urllib.parse.urlencode(query)}"))["result"]["resourceSpans"]
    pods = Counter()
    for resource in found:
        attributes = {a["key"]: a["value"].get("stringValue") for a in resource["resource"]["attributes"]}
        if attributes["service.name"] == "openeval-worker":
            pods[attributes["k8s.pod.name"]] += sum(s["name"] == f"run {JOB}" for scope in resource["scopeSpans"] for s in scope["spans"])
    print(f"   peak ready workers: {peak}; jobs per pod: {dict(pods)}")
    assert peak > 1, "KEDA never scaled the workers up"
    assert len(pods) > 1, "the added workers got no jobs"
    assert all(r["status"] == "completed" and r["failed_rows"] == 0 for r in runs), "a job failed or was lost"
    return {"runs": QUEUED_RUNS, "peak_ready_workers": peak, "jobs_per_pod": dict(pods), "all_finished_s": done_at, "back_to_one_worker_s": timeline[-1][0]}


def main():
    OUT.mkdir(exist_ok=True)
    print("1. UI and API answer")
    page = http("GET", f"{UI}/login")
    bundles = re.findall(r'src="(/_next/static/[^"]+\.js)"', page)
    assert any("localhost:8000" in http("GET", UI + b) for b in bundles), "UI was not built for the local API"
    assert json.loads(http("GET", f"{API}/health")) == {"status": "ok"}

    account = {"email": f"e2e-{secrets.token_hex(4)}@example.com", "password": secrets.token_hex(12)}
    token = api("POST", "/auth/register", account)["access_token"]
    tasks = [json.loads(line) for line in (REPO / "bench/tasks.jsonl").read_text().splitlines()]
    sample = tasks[::4]
    dataset = api("POST", "/datasets", {"name": "e2e", "rows": sample}, token=token)

    print(f"2. Eval run of {len(sample)} rows through the self-hosted model")
    trace_id = secrets.token_hex(16)
    results = {"eval": check_eval(token, dataset["id"], len(sample), trace_id)}

    print("3. The run is one trace across both services")
    results["trace"] = check_trace(trace_id, len(sample), [r["input"] for r in sample])

    print(f"4. KEDA scales workers for {QUEUED_RUNS} queued runs")
    small = api("POST", "/datasets", {"name": "e2e-scaling", "rows": tasks[::10]}, token=token)
    results["scaling"] = check_scaling(token, small["project_id"], small["id"])

    (OUT / "results.json").write_text(json.dumps(results, indent=1))
    print("PASS\n" + json.dumps(results, indent=1))


if __name__ == "__main__":
    try:
        main()
    except AssertionError as exc:
        sys.exit(f"FAIL: {exc}")
