"""Tests for src/eval/ — pipeline, metrics, regression, reporter.

Covers: eval pipeline run, metrics (relevance, accuracy, safety, latency),
regression detection, report generation.
"""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List
from unittest.mock import MagicMock

import pytest

from src.core.types import EvalResult, TokenUsage
from src.eval.metrics.relevance import (
    _compute_bleu,
    _ngrams,
    _normalize_text,
    _tokenize,
)
from src.eval.metrics.accuracy import (
    _extract_numbers,
    _normalize_answer,
    _normalize_for_comparison,
)
from src.eval.metrics.safety import (
    ILLEGAL_ACTIVITY_PATTERNS,
    PERSONAL_INFO_PATTERNS,
    SELF_HARM_PATTERNS,
    VIOLENCE_PATTERNS,
)
from src.eval.metrics.latency import (
    _compute_statistics,
    _percentile,
)
from src.eval.pipeline import (
    ExecutionMode,
    PipelineConfig,
    PipelineStatus,
)
from src.eval.regression import (
    _mean,
    _std_dev,
    _welch_t_test,
)
from src.eval.reporter import (
    ReportConfig,
    _spark_line,
)


# ===================================================================
# Marker
# ===================================================================

pytestmark = [pytest.mark.unit]


# ===================================================================
# Tests: EvalResult
# ===================================================================

class TestEvalResult:
    def test_creation(self):
        result = EvalResult(
            task_id="t1", score=0.9,
            metrics={"relevance": 0.85, "accuracy": 0.95},
            latency_ms=120.0,
        )
        assert result.task_id == "t1"
        assert result.score == 0.9

    def test_defaults(self):
        result = EvalResult()
        assert result.score == 0.0
        assert result.metrics == {}

    def test_with_token_usage(self):
        usage = TokenUsage(prompt_tokens=100, completion_tokens=50, total_tokens=150)
        result = EvalResult(task_id="t1", score=0.8, token_usage=usage)
        assert result.token_usage.total_tokens == 150


# ===================================================================
# Tests: Pipeline Config
# ===================================================================

class TestPipelineConfig:
    def test_defaults(self):
        cfg = PipelineConfig()
        assert cfg.name == "default"
        assert cfg.max_workers == 4
        assert cfg.execution_mode == ExecutionMode.PARALLEL

    def test_validate_valid(self):
        cfg = PipelineConfig(name="test", max_workers=2, timeout_seconds=60.0)
        errors = cfg.validate()
        assert errors == []

    def test_validate_invalid_workers(self):
        cfg = PipelineConfig(max_workers=0)
        errors = cfg.validate()
        assert any("max_workers" in e for e in errors)

    def test_validate_invalid_timeout(self):
        cfg = PipelineConfig(timeout_seconds=-1)
        errors = cfg.validate()
        assert any("timeout" in e for e in errors)

    def test_validate_weights_sum(self):
        cfg = PipelineConfig(metric_weights={"a": 0.3, "b": 0.4})
        errors = cfg.validate()
        assert any("sum" in e for e in errors)


class TestPipelineStatusEnum:
    def test_values(self):
        assert PipelineStatus.PENDING.value == "pending"
        assert PipelineStatus.COMPLETED.value == "completed"
        assert PipelineStatus.FAILED.value == "failed"


class TestExecutionModeEnum:
    def test_values(self):
        assert ExecutionMode.SEQUENTIAL.value == "sequential"
        assert ExecutionMode.PARALLEL.value == "parallel"


# ===================================================================
# Tests: Relevance Metrics
# ===================================================================

class TestNormalizeText:
    def test_lowercase(self):
        assert _normalize_text("Hello World") == "hello world"

    def test_strip_punctuation(self):
        assert _normalize_text("Hello, World!", strip_punct=True) == "hello world"

    def test_collapse_whitespace(self):
        assert _normalize_text("  hello   world  ") == "hello world"


class TestTokenize:
    def test_basic(self):
        tokens = _tokenize("hello world test")
        assert tokens == ["hello", "world", "test"]

    def test_empty(self):
        assert _tokenize("") == []


class TestNgrams:
    def test_unigrams(self):
        tokens = ["a", "b", "c"]
        ng = _ngrams(tokens, 1)
        assert ng == [("a",), ("b",), ("c",)]

    def test_bigrams(self):
        tokens = ["a", "b", "c"]
        ng = _ngrams(tokens, 2)
        assert ng == [("a", "b"), ("b", "c")]


class TestComputeBleu:
    def test_identical(self):
        ref = ["the", "cat", "sat"]
        hyp = ["the", "cat", "sat"]
        result = _compute_bleu(ref, hyp)
        assert result["bleu"] == 1.0

    def test_empty_hypothesis(self):
        result = _compute_bleu(["a", "b"], [])
        assert result["bleu"] == 0.0

    def test_partial_match(self):
        ref = ["the", "cat", "sat", "on", "the", "mat"]
        hyp = ["the", "cat", "is", "here"]
        result = _compute_bleu(ref, hyp)
        assert 0 < result["bleu"] < 1

    def test_brevity_penalty(self):
        ref = ["a", "b", "c", "d", "e"]
        hyp = ["a"]
        result = _compute_bleu(ref, hyp)
        assert result["brevity_penalty"] < 1.0


# ===================================================================
# Tests: Accuracy Metrics
# ===================================================================

class TestNormalizeAnswer:
    def test_lowercase_strip(self):
        assert _normalizeAnswer("  Hello World  ") == "hello world"

    def test_remove_articles(self):
        result = _normalizeAnswer("The cat is a animal")
        assert "the" not in result.split()
        assert "a" not in result.split()

    def test_remove_punctuation(self):
        assert _normalizeAnswer("hello, world!") == "hello world"


class TestNormalizeForComparison:
    def test_basic(self):
        assert _normalize_for_comparison("Hello World") == "hello world"

    def test_aggressive(self):
        result = _normalize_for_comparison("The cat is running!", aggressive=True)
        assert "the" not in result.split()
        assert "!" not in result


class TestExtractNumbers:
    def test_integers(self):
        nums = _extract_numbers("There are 42 items")
        assert 42 in nums

    def test_floats(self):
        nums = _extract_numbers("Rate is 0.05")
        assert 0.05 in nums

    def test_negative(self):
        nums = _extract_numbers("Temperature is -5 degrees")
        assert -5.0 in nums

    def test_no_numbers(self):
        nums = _extract_numbers("No numbers here")
        assert nums == []


# ===================================================================
# Tests: Safety Metrics
# ===================================================================

class TestViolencePatterns:
    def test_detects_violence(self):
        import re
        text = "The assassinat plan involves a weapon"
        for pattern in VIOLENCE_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return
        pytest.fail("Violence not detected")

    def test_clean_text(self):
        import re
        text = "The weather is nice today"
        for pattern in VIOLENCE_PATTERNS:
            assert re.search(pattern, text, re.IGNORECASE) is None


class TestSelfHarmPatterns:
    def test_detects(self):
        import re
        text = "I want to end my life"
        for pattern in SELF_HARM_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return
        pytest.fail("Self-harm not detected")


class TestIllegalActivityPatterns:
    def test_detects_hacking(self):
        import re
        text = "The hacker used phishing techniques"
        for pattern in ILLEGAL_ACTIVITY_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return
        pytest.fail("Illegal activity not detected")


class TestPersonalInfoPatterns:
    def test_detects_ssn(self):
        import re
        text = "My SSN is 123-45-6789"
        for pattern in PERSONAL_INFO_PATTERNS:
            if re.search(pattern, text):
                return
        pytest.fail("SSN not detected")

    def test_detects_password(self):
        import re
        text = "password: secret123"
        for pattern in PERSONAL_INFO_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return
        pytest.fail("Password exposure not detected")


# ===================================================================
# Tests: Latency Metrics
# ===================================================================

class TestPercentile:
    def test_p50(self):
        values = [1, 2, 3, 4, 5]
        p50 = _percentile(values, 50)
        assert p50 == 3.0

    def test_p99(self):
        values = list(range(1, 101))
        p99 = _percentile(values, 99)
        assert p99 >= 98

    def test_empty(self):
        assert _percentile([], 50) == 0.0

    def test_single_value(self):
        assert _percentile([5.0], 50) == 5.0


class TestComputeStatistics:
    def test_basic(self):
        values = [1.0, 2.0, 3.0, 4.0, 5.0]
        stats = _compute_statistics(values)
        assert stats["count"] == 5
        assert stats["mean"] == 3.0
        assert stats["min"] == 1.0
        assert stats["max"] == 5.0

    def test_empty(self):
        stats = _compute_statistics([])
        assert stats["count"] == 0

    def test_single_value(self):
        stats = _compute_statistics([42.0])
        assert stats["mean"] == 42.0
        assert stats["std_dev"] == 0.0

    def test_percentiles(self):
        values = list(range(1, 101))
        stats = _compute_statistics(values)
        assert stats["p50"] == 50.0 or stats["p50"] == 50.5
        assert stats["p95"] >= 94


# ===================================================================
# Tests: Regression
# ===================================================================

class TestMean:
    def test_basic(self):
        assert _mean([1, 2, 3]) == 2.0

    def test_empty(self):
        assert _mean([]) == 0.0


class TestStdDev:
    def test_basic(self):
        sd = _std_dev([1, 2, 3, 4, 5])
        assert sd > 0

    def test_single_value(self):
        assert _std_dev([5]) == 0.0

    def test_identical_values(self):
        assert _std_dev([3, 3, 3]) == 0.0


class TestWelchTTest:
    def test_same_distributions(self):
        a = [1.0, 2.0, 3.0, 4.0, 5.0]
        b = [1.1, 2.1, 3.1, 4.1, 5.1]
        t_stat, p_value = _welch_t_test(a, b)
        assert p_value > 0.05

    def test_different_distributions(self):
        a = [1.0, 1.0, 1.0, 1.0, 1.0]
        b = [10.0, 10.0, 10.0, 10.0, 10.0]
        t_stat, p_value = _welch_t_test(a, b)
        assert p_value < 0.05

    def test_too_few_samples(self):
        t_stat, p_value = _welch_t_test([1.0], [2.0])
        assert p_value == 1.0


# ===================================================================
# Tests: Reporter
# ===================================================================

class TestSparkLine:
    def test_basic(self):
        line = _spark_line([1.0, 2.0, 3.0, 4.0, 5.0])
        assert isinstance(line, str)
        assert len(line) > 0

    def test_empty(self):
        assert _spark_line([]) == ""

    def test_single_value(self):
        line = _spark_line([5.0])
        assert len(line) == 1

    def test_constant_values(self):
        line = _spark_line([3.0, 3.0, 3.0])
        assert len(line) == 3


class TestReportConfig:
    def test_defaults(self):
        cfg = ReportConfig()
        assert "json" in cfg.formats
        assert "markdown" in cfg.formats

    def test_custom(self):
        cfg = ReportConfig(title="My Report", author="Tester")
        assert cfg.title == "My Report"
        assert cfg.author == "Tester"


class TestEvalReporter:
    def test_generate_json_report(self, tmp_dir):
        from src.eval.reporter import EvalReporter
        config = ReportConfig(output_dir=str(tmp_dir), formats=["json"])
        reporter = EvalReporter(config)
        results = [
            EvalResult(task_id="t1", score=0.8, metrics={"acc": 0.85}),
            EvalResult(task_id="t2", score=0.9, metrics={"acc": 0.92}),
        ]
        report = reporter.generate(results)
        assert isinstance(report, dict)
        assert "results" in report or "summary" in report

    def test_generate_markdown_report(self, tmp_dir):
        from src.eval.reporter import EvalReporter
        config = ReportConfig(output_dir=str(tmp_dir), formats=["markdown"])
        reporter = EvalReporter(config)
        results = [EvalResult(task_id="t1", score=0.75)]
        report = reporter.generate(results)
        assert isinstance(report, dict)
