import importlib.util
import json
from pathlib import Path

import pytest

BENCH = Path(__file__).parents[2] / "bench"
spec = importlib.util.spec_from_file_location("extraction_bench", BENCH / "extraction_bench.py")
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

GOLD = [{"name": "Asha Rao", "penalty_inr": 100000, "charging_section": "15HA"},
        {"name": "Asha Rao", "penalty_inr": 500000, "charging_section": "15HB"}]


def answer(rows):
    return json.dumps({"noticees": rows})


def test_right_answer_in_any_order_or_fence_is_solved():
    for text in (answer(GOLD), answer(GOLD[::-1]), f"```json\n{answer(GOLD)}\n```"):
        assert bench.score(text, GOLD)["solved"] == 1.0


def test_spelling_of_the_section_and_case_do_not_matter_but_values_do():
    rows = [{**GOLD[0], "name": "ASHA  RAO", "charging_section": "Section 15HA of the SEBI Act, 1992"}, GOLD[1]]
    assert bench.score(answer(rows), GOLD)["solved"] == 1.0
    assert bench.score(answer([{**GOLD[0], "penalty_inr": 10000}, GOLD[1]]), GOLD)["row_f1"] == 0.5


def test_neighbouring_sections_stay_distinct():
    gold = [{**GOLD[0], "charging_section": "15A(a)"}]
    for section, solved in (("15A (a) of SEBI Act", 1.0), ("15A(b)", 0.0), ("15A", 0.0), ("115A(a)", 0.0), (None, 0.0)):
        assert bench.score(answer([{**gold[0], "charging_section": section}]), gold)["solved"] == solved


def test_missing_added_and_repeated_rows_cost():
    assert bench.score(answer(GOLD[:1]), GOLD)["row_f1"] == pytest.approx(2 / 3)
    assert bench.score(answer(GOLD + [GOLD[0]]), GOLD)["row_f1"] == pytest.approx(4 / 5)
    assert bench.score(answer([]), GOLD) == {"solved": 0.0, "row_f1": 0.0, "name_amount_f1": 0.0, "valid": 1.0, "right_types": 1.0}


@pytest.mark.parametrize("text", ["", "No penalty.", '{"noticees": [', '{"rows": []}', '{"noticees": ["Asha"]}', '{"noticees": null}'])
def test_unusable_answers_are_invalid_misses(text):
    s = bench.score(text, GOLD)
    assert s["valid"] == 0.0 and s["solved"] == 0.0


def test_an_amount_written_as_text_is_flagged_and_wrong():
    s = bench.score(answer([{**GOLD[0], "penalty_inr": "1,00,000"}, GOLD[1]]), GOLD)
    assert s["valid"] == 1.0 and s["right_types"] == 0.0 and s["solved"] == 0.0


def test_mcnemar_counts_only_disagreements():
    assert bench.mcnemar([1, 1, 0], [1, 1, 0]) == (0, 0, 1.0)
    only_a, only_b, p = bench.mcnemar([1] * 10, [0] * 10)
    assert (only_a, only_b) == (10, 0) and p == pytest.approx(2 / 1024)


def test_tasks_are_labelled_and_their_own_answers_score_full_marks():
    tasks = [json.loads(line) for line in (BENCH / "extraction_tasks.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len({t["id"] for t in tasks}) == len(tasks) >= 50
    assert all(bench.score(answer(t["rows"]), t["rows"])["solved"] == 1.0 for t in tasks)


def test_published_report_matches_the_saved_answers():
    files = sorted((BENCH / "results" / "extraction").glob("*.json"))
    assert files
    assert bench.report(files) == (BENCH / "EXTRACTION.md").read_text(encoding="utf-8")
