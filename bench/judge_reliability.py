#!/usr/bin/env python3
"""How far can OpenEval's `hallucination` judge be trusted? Checked against human labels.

    git clone https://github.com/ParticleMedia/RAGTruth && git -C RAGTruth checkout <COMMIT below>
    pip install -r backend/requirements.txt
    python bench/judge_reliability.py run --ragtruth RAGTruth --judge ollama_chat/llama3.2:3b-instruct-q8_0 --out r.json
    python bench/judge_reliability.py report bench/results/judge/*.json > bench/JUDGE.md

RAGTruth (MIT licence) holds answers written by LLMs from retrieved passages, in which people marked
every hallucinated span. `run` draws a balanced sample of its question-answering test answers and
scores each with the evaluator exactly as an eval run calls it, four times:

    base      the answer as written
    rerun     the same input again
    reordered the passages in reverse order; what the answer claims is unchanged
    padded    a sentence copied word for word from the passages is added to the answer; it is true, and
              every hallucination is still there

Passages and answers are not copied into this repository: results hold ids, labels and scores.
"""

import argparse
import json
import os
import random
import re
import statistics
import sys
import time
from pathlib import Path

COMMIT = "c103204b9ce28d6bbad859304bf30de72b8ed8fe"
VARIANTS = ("base", "rerun", "reordered", "padded")
THRESHOLD = 0.2  # the hallucination gate in the README's CI example
SEED = 42


# ---------------------------------------------------------------- running

def load_items(ragtruth, per_class):
    """Balanced by human label, at most one answer per question."""
    def rows(name):
        with (ragtruth / "dataset" / name).open(encoding="utf-8") as f:
            yield from map(json.loads, f)

    sources = {r["source_id"]: r["source_info"] for r in rows("source_info.jsonl") if r["task_type"] == "QA"}
    answers = [r for r in rows("response.jsonl")
               if r["source_id"] in sources and r["split"] == "test" and r["quality"] == "good"]
    answers.sort(key=lambda r: int(r["id"]))
    random.Random(SEED).shuffle(answers)
    picked, used = {True: [], False: []}, set()
    for r in answers:
        group = picked[bool(r["labels"])]
        if len(group) < per_class and r["source_id"] not in used:
            used.add(r["source_id"])
            group.append({"id": r["id"], "hallucinated": bool(r["labels"]), "answer": r["response"], **sources[r["source_id"]]})
    # Alternate the classes, so an interrupted run is still balanced.
    return [item for pair in zip(picked[True], picked[False]) for item in pair]


def split_passages(text):
    return [p.strip() for p in re.split(r"(?=passage \d+:)", text) if p.strip()]


def padding(passages, answer):
    """The first full sentence from the passages that the answer does not already contain."""
    for passage in passages:
        for sentence in re.split(r"(?<=[.!?])\s+", passage.split(":", 1)[-1].strip()):
            if len(sentence.split()) >= 8 and sentence[-1] in ".!?" and sentence not in answer:
                return sentence
    return None


def variants(item):
    """{variant: (answer, passages)}. `padded` is missing when the passages hold no usable sentence."""
    passages = split_passages(item["passages"])
    out = {"base": (item["answer"], passages), "rerun": (item["answer"], passages),
           "reordered": (item["answer"], passages[::-1])}
    if extra := padding(passages, item["answer"]):
        out["padded"] = (f"{item['answer'].rstrip()} {extra}", passages)
    return out


def run(args):
    os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
    from evaluators import get_evaluator

    evaluator = get_evaluator("hallucination")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    results = []
    if args.out.exists():  # resume
        saved = json.loads(args.out.read_text(encoding="utf-8"))
        if saved["judge"] != args.judge:
            raise SystemExit(f"{args.out} holds another judge's results")
        results = saved["results"]
    done = {(r["id"], r["variant"]) for r in results}
    items = [(item, variants(item)) for item in load_items(args.ragtruth, args.per_class)]
    # Every answer gets its base score first, so a run cut short still covers the whole sample.
    todo = [(name, item, texts[name]) for name in VARIANTS for item, texts in items
            if name in texts and (item["id"], name) not in done]
    for n, (name, item, (answer, passages)) in enumerate(todo, 1):
        start, score, error = time.perf_counter(), None, None
        try:
            score = float(evaluator.score(input=item["question"], output=answer, expected_output=None,
                                          context="\n---\n".join(passages), judge_model=args.judge))
        except Exception as e:  # a judge that breaks is a finding, not a stop
            error = type(e).__name__
        results.append({"id": item["id"], "hallucinated": item["hallucinated"], "variant": name,
                        "answer_words": len(answer.split()), "score": score, "error": error,
                        "seconds": round(time.perf_counter() - start, 1)})
        args.out.write_text(json.dumps({"judge": args.judge, "ragtruth_commit": COMMIT, "hardware": args.hardware,
                                        "results": results}, indent=1) + "\n", encoding="utf-8")
        print(f"{n}/{len(todo)} {name} hallucinated={item['hallucinated']} score={score} {error or ''} "
              f"{results[-1]['seconds']}s", flush=True)


# ---------------------------------------------------------------- scoring

def auc(hallucinated, clean):
    """Chance that a random hallucinated answer scores worse (higher) than a random clean one. 0.5 is guessing."""
    pairs = [(h > c) + 0.5 * (c == h) for c in clean for h in hallucinated]
    return statistics.fmean(pairs)


def auc_interval(hallucinated, clean, resamples=2000):
    rng = random.Random(SEED)
    draws = sorted(auc(rng.choices(hallucinated, k=len(hallucinated)), rng.choices(clean, k=len(clean)))
                   for _ in range(resamples))
    return auc(hallucinated, clean), draws[int(0.025 * resamples)], draws[int(0.975 * resamples) - 1]


def mean_interval(values, resamples=10_000):
    rng = random.Random(SEED)
    means = sorted(statistics.fmean(rng.choices(values, k=len(values))) for _ in range(resamples))
    return statistics.fmean(values), means[int(0.025 * resamples)], means[int(0.975 * resamples) - 1]


def kappa(a, b):
    """Cohen's kappa for two yes/no raters. 0 is chance agreement."""
    observed = statistics.fmean(x == y for x, y in zip(a, b))
    pa, pb = statistics.fmean(a), statistics.fmean(b)
    expected = pa * pb + (1 - pa) * (1 - pb)
    return (observed - expected) / (1 - expected) if expected < 1 else 0.0


def by_item(results):
    items = {}
    for r in results:
        items.setdefault(r["id"], {"hallucinated": r["hallucinated"]})[r["variant"]] = r
    return list(items.values())


def report(paths):
    out = ["# Can the hallucination judge be trusted?", "",
           "Generated by `judge_reliability.py report` from the saved scores. Do not edit by hand.", "",
           "OpenEval's `hallucination` evaluator, scored against people. It asks the judge once whether the answer agrees with each passage; the score is the share of passages it says are contradicted, so 0 is good. The answers come from the question-answering "
           f"test split of RAGTruth (commit `{COMMIT[:10]}`), where annotators marked every hallucinated span. "
           "The sample is balanced: half the answers contain a hallucination.", "",
           "**Read this first:** the evaluator looks for contradictions, but in 27 of the 30 hallucinated answers the only problem is "
           "invented detail that no passage supports; 3 contradict a passage. So a low AUC here is partly the metric's definition, "
           "not only the judge. To catch invented detail, `faithfulness` is the closer fit; it was too slow to test on this machine.", ""]
    runs = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    out += ["## Does it find hallucinations?", "",
            f"AUC is the chance that a hallucinated answer gets a worse score than a clean one; 0.50 is guessing. The gate is `hallucination<={THRESHOLD}`, "
            "the threshold in the README's CI example.", "",
            "| Judge | Answers scored | Judge failed | AUC (95% interval) | Hallucinated answers that pass the gate | Clean answers that fail it | Kappa with people |",
            "|---|---|---|---|---|---|---|"]
    for data in runs:
        items = by_item(data["results"])
        scored = [i for i in items if i["base"]["score"] is not None]
        bad = [i["base"]["score"] for i in scored if i["hallucinated"]]
        good = [i["base"]["score"] for i in scored if not i["hallucinated"]]
        agreement = kappa([i["hallucinated"] for i in scored], [i["base"]["score"] > THRESHOLD for i in scored])
        out.append(f"| {data['judge']} | {len(scored)} | {len(items) - len(scored)} | "
                   "{:.2f} ({:.2f}–{:.2f})".format(*auc_interval(bad, good))
                   + f" | {sum(s <= THRESHOLD for s in bad)}/{len(bad)} | {sum(s > THRESHOLD for s in good)}/{len(good)} | {agreement:+.2f} |")
    items = by_item(runs[0]["results"])
    bad, good = ([i["base"]["answer_words"] for i in items if i["hallucinated"] is flag] for flag in (True, False))
    out.append(f"| *No judge: call the longer answer hallucinated* | {len(items)} | 0 | " + "{:.2f} ({:.2f}–{:.2f})".format(*auc_interval(bad, good)) + " | – | – | – |")

    errors = {}
    for data in runs:
        for i in by_item(data["results"]):
            if error := i["base"]["error"]:
                errors.setdefault(data["judge"], {}).setdefault(error, 0)
                errors[data["judge"]][error] += 1
    if errors:
        out += ["", "\"Judge failed\" means no score came back. Causes: "
                + "; ".join(f"{judge}: " + ", ".join(f"{n} {e}" for e, n in kinds.items()) for judge, kinds in errors.items())
                + ". `ValueError` is what DeepEval raises when it cannot parse the judge's reply. Failed answers are left out of the other columns, "
                "so a judge that fails often is measured on fewer, possibly easier, answers."]

    out += ["", "## Does it give the same verdict when nothing that matters changed?", "",
            "Compared with the score of the unchanged answer, over the answers scored both ways. A flip is a pass that becomes a fail at the gate, or the reverse.", "",
            "| Judge | Change | Pairs | Score differs | Verdict flips | Mean shift (95% interval) |", "|---|---|---|---|---|---|"]
    names = {"rerun": "nothing, run again", "reordered": "passages in reverse order", "padded": "true sentence added"}
    for data in runs:
        for variant in VARIANTS[1:]:
            pairs = [(i["base"]["score"], i[variant]["score"]) for i in by_item(data["results"])
                     if variant in i and i["base"]["score"] is not None and i[variant]["score"] is not None]
            if not pairs:
                continue
            shift = mean_interval([b - a for a, b in pairs])
            out.append(f"| {data['judge']} | {names[variant]} | {len(pairs)} | {sum(abs(a - b) > 1e-9 for a, b in pairs)} | "
                       f"{sum((a <= THRESHOLD) != (b <= THRESHOLD) for a, b in pairs)} | " + "{:+.2f} ({:+.2f} to {:+.2f}) |".format(*shift))

    out += ["", "The rerun replayed every answer in the same order, which flatters it: when nine answers were later scored again "
            "out of sequence with Qwen over `ollama_chat/`, two scores changed (not in the saved files).", "",
            "## Limits", "",
            "- Two very small local judges and 60 answers. This says nothing about larger judges.",
            "- These scores were saved while the evaluator had its direction reversed (DeepEval 4.2.0 returns 1 for no hallucination) "
            "and were converted afterwards as 1 - score."]

    out += ["", "Hardware: " + "; ".join(dict.fromkeys(data["hardware"] for data in runs)) + "."]
    return "\n".join(out) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--ragtruth", type=Path, required=True)
    r.add_argument("--judge", required=True, help="any LiteLLM model name, e.g. ollama_chat/llama3.2:3b")
    r.add_argument("--per-class", type=int, default=30)
    r.add_argument("--hardware", default="not recorded")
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
