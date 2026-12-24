import json
from unittest.mock import patch

import pytest

from evaluators.exact_match import ExactMatchEvaluator, F1Evaluator
from evaluators.faithfulness import FaithfulnessEvaluator
from evaluators.hallucination import HallucinationEvaluator
from evaluators.relevance import AnswerRelevanceEvaluator


def test_exact_match_true():
    assert ExactMatchEvaluator().score(input="q", output="Paris", expected_output=" paris ", context=None, judge_model="x") == 1.0


def test_exact_match_false():
    assert ExactMatchEvaluator().score(input="q", output="London", expected_output="Paris", context=None, judge_model="x") == 0.0


def test_f1_partial_overlap():
    score = F1Evaluator().score(input="q", output="the cat sat", expected_output="the cat sat on mat", context=None, judge_model="x")
    assert 0 < score < 1


def test_f1_no_overlap():
    assert F1Evaluator().score(input="q", output="foo bar", expected_output="baz qux", context=None, judge_model="x") == 0.0


def test_faithfulness_no_context_returns_perfect_score():
    assert FaithfulnessEvaluator().score(input="q", output="a", expected_output=None, context=None, judge_model="x") == 1.0


def test_hallucination_no_context_returns_zero():
    assert HallucinationEvaluator().score(input="q", output="a", expected_output=None, context=None, judge_model="x") == 0.0


@pytest.mark.parametrize("verdicts,expected", [(["yes", "yes"], 0.0), (["no", "yes"], 0.5), (["no", "no"], 1.0)])
@patch("evaluators.deepeval_llm.LiteLLMDeepEvalModel.generate")
def test_hallucination_score_is_the_share_of_contradicted_documents(mock_generate, verdicts, expected):
    """Runs the real DeepEval metric, so an upgrade that changes its direction fails here."""
    mock_generate.return_value = json.dumps({"verdicts": [{"verdict": v, "reason": "r"} for v in verdicts]})
    score = HallucinationEvaluator().score(input="q", output="a", expected_output=None, context="one\n---\ntwo", judge_model="x")
    assert score == expected


@patch("evaluators.faithfulness.FaithfulnessMetric")
def test_faithfulness_with_context_calls_deepeval_metric(mock_metric_cls):
    mock_metric_cls.return_value.measure.return_value = 0.8
    score = FaithfulnessEvaluator().score(input="q", output="a", expected_output=None, context="ctx", judge_model="x")
    assert score == 0.8
    mock_metric_cls.return_value.measure.assert_called_once()


@patch("evaluators.relevance.AnswerRelevancyMetric")
def test_answer_relevance_calls_deepeval_metric(mock_metric_cls):
    mock_metric_cls.return_value.measure.return_value = 0.5
    score = AnswerRelevanceEvaluator().score(input="q", output="a", expected_output=None, context=None, judge_model="x")
    assert score == 0.5
    mock_metric_cls.return_value.measure.assert_called_once()
