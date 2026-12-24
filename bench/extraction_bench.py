#!/usr/bin/env python3
"""Does forcing JSON, or shrinking the weights, change what a small model extracts? Standard library only.

    ollama pull qwen2.5:1.5b-instruct-q4_K_M        # and -q8_0, -fp16
    python extraction_bench.py run --model qwen2.5:1.5b-instruct-q4_K_M --mode schema --out r.json
    python extraction_bench.py report results/extraction/*.json > EXTRACTION.md

`run` asks an Ollama server for the penalties in each order of extraction_tasks.jsonl, once, at
temperature 0. `--mode prompt` only asks for JSON; `--mode schema` also constrains decoding to a JSON
schema. The prompt is identical, so the two differ in the constraint alone. `report` only reads the
saved answers.

The orders are synthetic: text written around a known answer by indic-reg-ft's data/synthetic.py
(test split, seed 42). That gives exact ground truth, and no evidence about real documents.
"""

import argparse
import json
import math
import random
import re
import statistics
import time
import urllib.request
from pathlib import Path

TASKS = Path(__file__).with_name("extraction_tasks.jsonl")
PROMPT = """Extract every penalty that this order imposes.

Answer with JSON only, in this form:
{{"noticees": [{{"name": "...", "penalty_inr": 100000, "charging_section": "15HB"}}]}}

- One entry per person and penalty. Repeat the name if one person gets two penalties.
- penalty_inr is a whole number of rupees without commas. 1,00,000 is 100000.
- charging_section is the section of the SEBI Act the penalty is imposed under.
- If the order imposes no penalty on a person, use null for penalty_inr and charging_section.

Order:
{text}"""
SECTION = re.compile(r"\b15[a-z]{1,2}\b(?:\s*\([a-z]\))?")
SCHEMA = {
    "type": "object",
    "properties": {"noticees": {"type": "array", "items": {
        "type": "object",
        "properties": {"name": {"type": "string"}, "penalty_inr": {"type": ["integer", "null"]},
                       "charging_section": {"type": ["string", "null"]}},
        "required": ["name", "penalty_inr", "charging_section"]}}},
    "required": ["noticees"],
}


# ---------------------------------------------------------------- running

def ask(base_url, model, mode, text):
    body = {"model": model, "stream": False, "messages": [{"role": "user", "content": PROMPT.format(text=text)}],
            "options": {"temperature": 0, "seed": 42, "num_predict": 512, "num_ctx": 4096}}
    if mode == "schema":
        body["format"] = SCHEMA
    request = urllib.request.Request(f"{base_url}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
    start = time.perf_counter()
    with urllib.request.urlopen(request, timeout=600) as response:
        reply = json.load(response)
    return {"answer": reply["message"]["content"], "seconds": round(time.perf_counter() - start, 3),
            "output_tokens": reply["eval_count"], "decode_seconds": round(reply["eval_duration"] / 1e9, 3)}


def run(args):
    tasks = [json.loads(line) for line in TASKS.read_text(encoding="utf-8").splitlines()][:args.limit]
    ask(args.base_url, args.model, args.mode, "Warm-up.")  # loads the model outside the timings
    results = []
    for i, task in enumerate(tasks, 1):
        results.append({"id": task["id"], **ask(args.base_url, args.model, args.mode, task["text"])})
        if i % 20 == 0:
            print(f"{args.model} {args.mode}: {i}/{len(tasks)}", flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"model": args.model, "mode": args.mode, "hardware": args.hardware,
                                    "results": results}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- scoring

def parse(answer):
    """(rows, problem). A Markdown fence around the object is fine; anything else that is not the asked-for shape is not."""
    start, end = answer.find("{"), answer.rfind("}")
    try:
        rows = json.loads(answer[start:end + 1])["noticees"]
        if not all(isinstance(r, dict) for r in rows):
            raise TypeError
    except (ValueError, KeyError, TypeError):
        return [], "invalid"
    ok = all(isinstance(r.get("name"), str) and (r.get("penalty_inr") is None or type(r["penalty_inr"]) is int)
             and isinstance(r.get("charging_section"), (str, type(None))) for r in rows)
    return rows, None if ok else "wrong types"


def key(row, fields):
    """Case, spacing and "section 15HB of the SEBI Act, 1992" for "15HB" are not reading errors."""
    out = []
    for f in fields:
        value = row.get(f)
        if isinstance(value, str):
            value = " ".join(value.lower().split())
            if f == "charging_section" and (section := SECTION.search(value)):
                value = section.group().replace(" ", "")
        out.append(value)
    return tuple(out)


def f1(predicted, gold, fields):
    predicted, gold = [key(r, fields) for r in predicted], [key(r, fields) for r in gold]
    left, hits = list(gold), 0
    for row in predicted:
        if row in left:
            left.remove(row)
            hits += 1
    return 2 * hits / (len(predicted) + len(gold)) if predicted or gold else 1.0


def score(answer, gold):
    rows, problem = parse(answer)
    full = f1(rows, gold, ("name", "penalty_inr", "charging_section"))
    return {"solved": float(full == 1.0), "row_f1": full, "name_amount_f1": f1(rows, gold, ("name", "penalty_inr")),
            "valid": float(problem != "invalid"), "right_types": float(problem is None)}


def interval(values, resamples=10_000):
    rng, n = random.Random(42), len(values)
    means = sorted(statistics.fmean(rng.choices(values, k=n)) for _ in range(resamples))
    return statistics.fmean(values), means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]


def mcnemar(a, b):
    """Exact two-sided p for paired yes/no outcomes: (only a, only b, p)."""
    only_a = sum(1 for x, y in zip(a, b) if x and not y)
    only_b = sum(1 for x, y in zip(a, b) if y and not x)
    n = only_a + only_b
    tail = sum(math.comb(n, i) for i in range(min(only_a, only_b) + 1)) / 2 ** n
    return only_a, only_b, min(1.0, 2 * tail)


# ---------------------------------------------------------------- reporting

def report(paths):
    tasks = {t["id"]: t for t in map(json.loads, TASKS.read_text(encoding="utf-8").splitlines())}
    runs = {}
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        ids = [r["id"] for r in data["results"]]
        runs[data["model"], data["mode"]] = {**data, "ids": ids, "scores": [
            score(r["answer"], tasks[r["id"]]["rows"]) for r in data["results"]]}
    if len({tuple(r["ids"]) for r in runs.values()}) != 1:
        raise SystemExit("the runs cover different orders")
    order = sorted(runs, key=lambda k: (["fp16", "q8_0", "q4_K_M"].index(k[0].rsplit("-", 1)[1]), k[1]))
    ids = runs[order[0]]["ids"]
    out = ["# Structured output and quantization", "",
           "Generated by `extraction_bench.py report` from the raw answers. Do not edit by hand.", "",
           f"- Task: list every (person, penalty, section) in {len(ids)} **synthetic** regulatory orders with known answers",
           f"- Hardware: {runs[order[0]]['hardware']}",
           "- `prompt` asks for JSON; `schema` sends the same prompt and also constrains decoding to a JSON schema", "",
           "## Accuracy", "",
           "Solved means every row is right and nothing is added. Brackets are 95% bootstrap intervals over orders.", "",
           "| Weights | Mode | Solved | Row F1 | Name + amount F1 | Asked-for shape | Right types |", "|---|---|---|---|---|---|---|"]
    for model, mode in order:
        s = runs[model, mode]["scores"]
        cells = ["{:.2f} ({:.2f}–{:.2f})".format(*interval([x[m] for x in s])) for m in ("solved", "row_f1", "name_amount_f1")]
        counts = [f"{sum(x[m] for x in s):.0f}/{len(s)}" for m in ("valid", "right_types")]
        out.append(f"| {model.rsplit('-', 1)[1]} | {mode} | " + " | ".join(cells + counts) + " |")

    trapped = [sum(any(row.get("name") == "Reliance" for row in parse(r["answer"])[0]) for r in runs[k]["results"]) for k in order]
    out += ["", f"Known quirk: the test phrase \"Reliance was placed on an earlier order\" makes the model list a person called Reliance "
            f"in {min(trapped)} to {max(trapped)} of {len(ids)} answers. It hits every row about equally, so it lowers the scores "
            "but not the comparisons."]
    out += ["", "## Paired comparisons", "", "p is an exact McNemar test on the orders where the two disagree. The last column is B minus A.", "",
            "| A | B | Only A solved | Only B solved | p | Name + amount F1, difference |", "|---|---|---|---|---|---|"]
    weights = list(dict.fromkeys(m for m, _ in order))
    pairs = [((w, "prompt"), (w, "schema")) for w in weights]
    pairs += [((weights[0], mode), (w, mode)) for w in weights[1:] for mode in ("prompt", "schema")]
    for a, b in pairs:
        if a in runs and b in runs:
            only_a, only_b, p = mcnemar(*[[x["solved"] for x in runs[k]["scores"]] for k in (a, b)])
            label = [f"{k[0].rsplit('-', 1)[1]} {k[1]}" for k in (a, b)]
            out.append(f"| {label[0]} | {label[1]} | {only_a} | {only_b} | {p:.3f} | "
                       + "{:+.2f} ({:+.2f} to {:+.2f}) |".format(*interval([
                           y["name_amount_f1"] - x["name_amount_f1"]
                           for x, y in zip(runs[a]["scores"], runs[b]["scores"])])))

    kinds = list(dict.fromkeys(tasks[i]["kind"] for i in ids))
    out += ["", "## Solved by kind of order", "", "| Weights | Mode | " + " | ".join(
        f"{k} ({sum(tasks[i]['kind'] == k for i in ids)})" for k in kinds) + " |", "|---|---|" + "---|" * len(kinds)]
    for model, mode in order:
        s = runs[model, mode]["scores"]
        cells = [f"{sum(x['solved'] for x, i in zip(s, ids) if tasks[i]['kind'] == k):.0f}" for k in kinds]
        out.append(f"| {model.rsplit('-', 1)[1]} | {mode} | " + " | ".join(cells) + " |")

    out += ["", "## Speed", "", "One request at a time.", "",
            "| Weights | Mode | Median seconds per order | Output tokens per order | Decode tokens/s |", "|---|---|---|---|---|"]
    for model, mode in order:
        r = runs[model, mode]["results"]
        out.append(f"| {model.rsplit('-', 1)[1]} | {mode} | {statistics.median(x['seconds'] for x in r):.1f} | "
                   f"{statistics.fmean(x['output_tokens'] for x in r):.0f} | "
                   f"{sum(x['output_tokens'] for x in r) / sum(x['decode_seconds'] for x in r):.1f} |")
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--base-url", default="http://localhost:11434")
    r.add_argument("--model", required=True)
    r.add_argument("--mode", choices=["prompt", "schema"], required=True)
    r.add_argument("--hardware", default="not recorded")
    r.add_argument("--limit", type=int)
    r.add_argument("--out", type=Path, required=True)
    p = sub.add_parser("report")
    p.add_argument("files", nargs="+")
    args = ap.parse_args()
    if args.command == "run":
        run(args)
    else:
        print(report(args.files), end="")


if __name__ == "__main__":
    main()
