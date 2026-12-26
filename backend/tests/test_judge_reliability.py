import importlib.util
import json
from pathlib import Path

import pytest

BENCH = Path(__file__).parents[2] / "bench"
spec = importlib.util.spec_from_file_location("judge_reliability", BENCH / "judge_reliability.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

PASSAGES = "passage 1:Short one. The bridge was opened to traffic in the spring of 1931.\n\npassage 2:It is painted green.\n\n"
ITEM = {"id": "1", "hallucinated": True, "question": "q", "answer": "It opened in 1950.", "passages": PASSAGES}


def test_variants_change_only_what_they_say():
    v = bench.variants(ITEM)
    assert v["base"] == v["rerun"]
    assert v["reordered"] == (ITEM["answer"], v["base"][1][::-1]) and len(v["base"][1]) == 2
    answer, passages = v["padded"]
    assert answer == "It opened in 1950. The bridge was opened to traffic in the spring of 1931."
    assert passages == v["base"][1]


def test_no_padding_without_a_usable_sentence():
    assert "padded" not in bench.variants({**ITEM, "passages": "passage 1:Too short."})
    used = "The bridge was opened to traffic in the spring of 1931."
    assert "padded" not in bench.variants({**ITEM, "answer": used})


def test_sample_is_balanced_and_uses_each_question_once(tmp_path):
    (tmp_path / "dataset").mkdir()
    sources = [{"source_id": str(i), "task_type": "QA" if i < 20 else "Summary",
                "source_info": {"question": "q", "passages": PASSAGES}} for i in range(25)]
    answers = [{"id": str(n), "source_id": str(n % 25), "split": "test" if n < 90 else "train", "quality": "good",
                "labels": [{}] if n % 2 else [], "response": "a"} for n in range(100)]
    for name, rows in (("source_info", sources), ("response", answers)):
        (tmp_path / "dataset" / f"{name}.jsonl").write_text("\n".join(map(json.dumps, rows)))
    items = bench.load_items(tmp_path, 6)
    assert [i["hallucinated"] for i in items] == [True, False] * 6
    assert len({i["id"] for i in items}) == 12 and all(int(i["id"]) < 90 and int(i["id"]) % 25 < 20 for i in items)
    assert items == bench.load_items(tmp_path, 6)


def test_auc():
    assert bench.auc(hallucinated=[0.9, 1.0], clean=[0.0, 0.1]) == 1.0
    assert bench.auc([1.0], [1.0]) == 0.5
    assert bench.auc([0.0], [1.0]) == 0.0


def test_kappa():
    assert bench.kappa([True, False], [True, False]) == 1.0
    assert bench.kappa([True, False, True, False], [True, True, True, True]) == 0.0
    assert bench.kappa([True, False], [False, True]) == -1.0


def test_report_counts_failures_and_flips(tmp_path):
    rows = []
    for n, bad in enumerate([True, False] * 5):
        for variant in bench.VARIANTS:
            score = (1.0 if bad else 0.0) if variant != "padded" else 0.0
            rows.append({"id": str(n), "hallucinated": bad, "variant": variant, "answer_words": 5, "score": score,
                         "error": None, "seconds": 2.0})
    rows[0] = {**rows[0], "score": None, "error": "ValueError: bad JSON"}
    path = tmp_path / "r.json"
    path.write_text(json.dumps({"judge": "j", "hardware": "h", "results": rows}))
    out = bench.report([path])
    assert "| j | 9 | 1 | 1.00 (1.00–1.00) | 0/4 | 0/5 | +1.00 |" in out
    assert "| j | nothing, run again | 9 | 0 | 0 | +0.00 (+0.00 to +0.00) |" in out
    assert "| j | true sentence added | 9 | 4 | 4 |" in out


def test_published_report_matches_the_saved_scores():
    files = sorted((BENCH / "results" / "judge").glob("*.json"))
    assert files
    assert bench.report(files) == (BENCH / "JUDGE.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("path", sorted((BENCH / "results" / "judge").glob("*.json")), ids=lambda p: p.stem)
def test_results_hold_no_dataset_text(path):
    assert {k for r in json.loads(path.read_text())["results"] for k in r} == {
        "id", "hallucinated", "variant", "answer_words", "score", "error", "seconds"}
