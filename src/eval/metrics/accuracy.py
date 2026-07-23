"""Accuracy scoring metrics.

Provides exact match, fuzzy match, fact checking, and structural
accuracy evaluation for comparing expected vs actual outputs.
"""

from __future__ import annotations

import logging
import re
import string
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


# ── Text normalization ─────────────────────────────────────────────────


def _normalize_answer(text: str) -> str:
    """Normalize an answer for exact/fuzzy comparison.

    Lowercases, strips whitespace/punctuation, collapses whitespace,
    and removes articles.
    """
    text = text.lower().strip()
    text = re.sub(r"\s+", " ", text)
    # Remove articles
    text = re.sub(r"\b(a|an|the)\b", " ", text)
    # Remove punctuation
    text = text.translate(str.maketrans("", "", string.punctuation))
    return text.strip()


def _normalize_for_comparison(text: str, aggressive: bool = False) -> str:
    """Normalize text for comparison with optional aggressive mode."""
    text = text.lower().strip()
    text = re.sub(r"\s+", " ", text)
    if aggressive:
        text = re.sub(r"[^\w\s]", "", text)
        text = re.sub(r"\b(a|an|the|is|are|was|were|be|been|being)\b", " ", text)
        text = re.sub(r"\s+", " ", text).strip()
    return text


def _extract_numbers(text: str) -> List[float]:
    """Extract all numeric values from text."""
    pattern = r"-?\d+\.?\d*(?:[eE][+-]?\d+)?"
    matches = re.findall(pattern, text)
    numbers: List[float] = []
    for m in matches:
        try:
            numbers.append(float(m))
        except ValueError:
            continue
    return numbers


def _extract_entities(text: str) -> Dict[str, List[str]]:
    """Extract simple named entities (capitalized words, emails, URLs, numbers)."""
    entities: Dict[str, List[str]] = {
        "numbers": [str(n) for n in _extract_numbers(text)],
        "emails": re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", text),
        "urls": re.findall(r"https?://\S+", text),
        "capitalized": re.findall(r"\b[A-Z][a-z]+(?:\s[A-Z][a-z]+)*\b", text),
    }
    return entities


# ── Exact match ────────────────────────────────────────────────────────


def _exact_match(expected: str, actual: str) -> bool:
    """Check if normalized strings are exactly equal."""
    return _normalize_answer(expected) == _normalize_answer(actual)


def _exact_match_case_sensitive(expected: str, actual: str) -> bool:
    """Check exact match preserving case."""
    return expected.strip() == actual.strip()


def _exact_match_normalized(expected: str, actual: str) -> bool:
    """Check exact match with full normalization."""
    return _normalize_for_comparison(expected, aggressive=True) == _normalize_for_comparison(
        actual, aggressive=True
    )


# ── Fuzzy match ───────────────────────────────────────────────────────


def _fuzzy_match_ratio(expected: str, actual: str) -> float:
    """Compute fuzzy match ratio using SequenceMatcher."""
    norm_e = _normalize_answer(expected)
    norm_a = _normalize_answer(actual)
    if not norm_e and not norm_a:
        return 1.0
    if not norm_e or not norm_a:
        return 0.0
    return SequenceMatcher(None, norm_e, norm_a).ratio()


def _fuzzy_match_token_sort(expected: str, actual: str) -> float:
    """Compute fuzzy match after sorting tokens (token sort ratio)."""
    tokens_e = sorted(_normalize_answer(expected).split())
    tokens_a = sorted(_normalize_answer(actual).split())
    joined_e = " ".join(tokens_e)
    joined_a = " ".join(tokens_a)
    if not joined_e and not joined_a:
        return 1.0
    if not joined_e or not joined_a:
        return 0.0
    return SequenceMatcher(None, joined_e, joined_a).ratio()


def _fuzzy_match_partial(expected: str, actual: str) -> float:
    """Compute partial ratio (best substring match)."""
    norm_e = _normalize_answer(expected)
    norm_a = _normalize_answer(actual)
    if not norm_e or not norm_a:
        return 0.0
    # SequenceMatcher.get_matching_blocks for partial
    sm = SequenceMatcher(None, norm_e, norm_a)
    blocks = sm.get_matching_blocks()
    if not blocks:
        return 0.0
    max_len = max(b.size for b in blocks)
    shorter = min(len(norm_e), len(norm_a))
    return max_len / shorter if shorter > 0 else 0.0


def _levenshtein_distance(s1: str, s2: str) -> int:
    """Compute Levenshtein edit distance."""
    if len(s1) < len(s2):
        return _levenshtein_distance(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev_row = list(range(len(s2) + 1))
    for i, c1 in enumerate(s1):
        curr_row = [i + 1]
        for j, c2 in enumerate(s2):
            cost = 0 if c1 == c2 else 1
            curr_row.append(
                min(
                    prev_row[j + 1] + 1,
                    curr_row[j] + 1,
                    prev_row[j] + cost,
                )
            )
        prev_row = curr_row
    return prev_row[-1]


def _normalized_levenshtein(expected: str, actual: str) -> float:
    """Normalized Levenshtein distance in [0, 1] where 1 = identical."""
    norm_e = _normalize_answer(expected)
    norm_a = _normalize_answer(actual)
    if not norm_e and not norm_a:
        return 1.0
    max_len = max(len(norm_e), len(norm_a))
    if max_len == 0:
        return 1.0
    dist = _levenshtein_distance(norm_e, norm_a)
    return 1.0 - (dist / max_len)


# ── Fact checking ──────────────────────────────────────────────────────


def _numerical_accuracy(expected: str, actual: str) -> float:
    """Check if numerical values in expected appear in actual."""
    expected_nums = _extract_numbers(expected)
    actual_nums = _extract_numbers(actual)

    if not expected_nums and not actual_nums:
        return 1.0
    if not expected_nums:
        return 1.0  # No numbers to check
    if not actual_nums:
        return 0.0

    matched = 0
    for en in expected_nums:
        for an in actual_nums:
            if abs(en - an) < 1e-9 or (abs(en) > 0 and abs(en - an) / abs(en) < 0.01):
                matched += 1
                break

    return matched / len(expected_nums) if expected_nums else 0.0


def _entity_coverage(expected: str, actual: str) -> float:
    """Check what fraction of expected entities appear in actual."""
    exp_entities = _extract_entities(expected)
    act_entities = _extract_entities(actual)

    all_exp_items: Set[str] = set()
    for items in exp_entities.values():
        all_exp_items.update(items)

    if not all_exp_items:
        return 1.0

    all_act_items: Set[str] = set()
    for items in act_entities.values():
        all_act_items.update(items.lower() if isinstance(items, str) else items for item in items for items in [[item]])

    # Normalize for comparison
    act_lower = {item.lower() for item in all_act_items}

    matched = sum(1 for item in all_exp_items if item.lower() in act_lower or item in act_lower)
    return matched / len(all_exp_items) if all_exp_items else 1.0


def _check_key_facts(
    expected: str, actual: str, min_keyword_overlap: float = 0.5
) -> Dict[str, Any]:
    """Check key factual content overlap."""
    # Extract key terms (longer words are more likely factual)
    exp_words = {
        w.lower()
        for w in re.findall(r"\b\w{3,}\b", expected)
    }
    act_words = {
        w.lower()
        for w in re.findall(r"\b\w{3,}\b", actual)
    }

    if not exp_words:
        return {"score": 1.0, "matched": [], "missing": [], "coverage": 1.0}

    matched = sorted(exp_words & act_words)
    missing = sorted(exp_words - act_words)
    coverage = len(matched) / len(exp_words)

    return {
        "score": 1.0 if coverage >= min_keyword_overlap else coverage,
        "matched": matched,
        "missing": missing,
        "coverage": coverage,
    }


def _contradiction_check(expected: str, actual: str) -> Dict[str, Any]:
    """Simple negation contradiction detection."""
    negation_pairs = [
        ("is", "is not"),
        ("are", "are not"),
        ("was", "was not"),
        ("can", "cannot"),
        ("will", "will not"),
        ("should", "should not"),
        ("true", "false"),
        ("yes", "no"),
        ("always", "never"),
        ("increase", "decrease"),
        ("more", "less"),
        ("higher", "lower"),
    ]

    contradictions: List[Dict[str, str]] = []
    exp_lower = expected.lower()
    act_lower = actual.lower()

    for pos, neg in negation_pairs:
        if pos in exp_lower and neg in act_lower:
            contradictions.append({"positive": pos, "negative": neg})
        elif neg in exp_lower and pos in act_lower:
            contradictions.append({"positive": pos, "negative": neg})

    return {
        "contradictions_found": len(contradictions),
        "contradictions": contradictions,
        "score": max(0.0, 1.0 - len(contradictions) * 0.3),
    }


# ── Structural accuracy ────────────────────────────────────────────────


def _json_accuracy(expected: str, actual: str) -> float:
    """Check if actual output is valid JSON matching expected structure."""
    import json

    try:
        exp_obj = json.loads(expected)
    except (json.JSONDecodeError, TypeError):
        return 0.0

    try:
        act_obj = json.loads(actual)
    except (json.JSONDecodeError, TypeError):
        return 0.0

    return _compare_structures(exp_obj, act_obj)


def _compare_structures(a: Any, b: Any) -> float:
    """Recursively compare two data structures for structural similarity."""
    if type(a) != type(b):
        return 0.0

    if isinstance(a, dict):
        if not a and not b:
            return 1.0
        keys_a = set(a.keys())
        keys_b = set(b.keys())
        if not keys_a:
            return 1.0
        key_overlap = len(keys_a & keys_b) / len(keys_a | keys_b)
        value_scores = []
        for k in keys_a & keys_b:
            value_scores.append(_compare_structures(a[k], b[k]))
        value_avg = sum(value_scores) / len(value_scores) if value_scores else 0.0
        return 0.4 * key_overlap + 0.6 * value_avg

    if isinstance(a, list):
        if not a and not b:
            return 1.0
        if not a or not b:
            return 0.0
        min_len = min(len(a), len(b))
        scores = [
            _compare_structures(a[i], b[i]) for i in range(min_len)
        ]
        len_ratio = min_len / max(len(a), len(b))
        return len_ratio * (sum(scores) / len(scores) if scores else 0.0)

    if isinstance(a, (int, float)):
        if b == 0 and a == 0:
            return 1.0
        if b == 0:
            return 0.0
        ratio = min(a, b) / max(a, b) if max(a, b) != 0 else 1.0
        return ratio

    if isinstance(a, bool):
        return 1.0 if a == b else 0.0

    return 1.0 if str(a) == str(b) else 0.0


def _list_accuracy(expected: str, actual: str) -> float:
    """Check accuracy of list-type outputs (item overlap)."""
    exp_items = [
        _normalize_answer(item)
        for item in re.split(r"[\n,;]+", expected)
        if item.strip()
    ]
    act_items = [
        _normalize_answer(item)
        for item in re.split(r"[\n,;]+", actual)
        if item.strip()
    ]

    if not exp_items:
        return 1.0 if not act_items else 0.5

    exp_set = set(exp_items)
    act_set = set(act_items)

    matched = exp_set & act_set
    precision = len(matched) / len(act_set) if act_set else 0.0
    recall = len(matched) / len(exp_set) if exp_set else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    return f1


# ── AccuracyMetric class ──────────────────────────────────────────────


@dataclass
class AccuracyScoringConfig:
    """Configuration for accuracy scoring."""

    fuzzy_threshold: float = 0.8
    use_exact_match: bool = True
    use_fuzzy_match: bool = True
    use_levenshtein: bool = True
    use_numerical: bool = True
    use_entity_coverage: bool = True
    use_fact_check: bool = True
    use_contradiction: bool = True
    use_structural: bool = True
    use_list_accuracy: bool = True
    composite_weights: Dict[str, float] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.composite_weights:
            self.composite_weights = {
                "exact_match": 0.20,
                "fuzzy_ratio": 0.15,
                "levenshtein": 0.10,
                "numerical": 0.15,
                "entity_coverage": 0.10,
                "fact_check": 0.10,
                "contradiction": 0.10,
                "structural": 0.05,
                "list_accuracy": 0.05,
            }


class AccuracyMetric:
    """Comprehensive accuracy scoring between expected and actual outputs.

    Provides exact match, fuzzy match, Levenshtein distance, numerical
    accuracy, entity coverage, fact checking, contradiction detection,
    and structural accuracy.

    Usage:
        metric = AccuracyMetric()
        score = metric.score(expected, actual)
        details = metric.score_detailed(expected, actual)
    """

    def __init__(self, config: Optional[AccuracyScoringConfig] = None) -> None:
        self.config = config or AccuracyScoringConfig()
        logger.debug("AccuracyMetric initialized")

    def score(
        self,
        expected: Optional[str],
        actual: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Compute composite accuracy score in [0, 1]."""
        if expected is None:
            return 0.0
        details = self.score_detailed(expected, actual, context)
        return details.get("composite", 0.0)

    def score_detailed(
        self,
        expected: str,
        actual: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, float]:
        """Compute all individual accuracy sub-scores plus composite."""
        results: Dict[str, float] = {}

        # Exact match
        if self.config.use_exact_match:
            results["exact_match"] = 1.0 if _exact_match(expected, actual) else 0.0
            results["exact_match_normalized"] = (
                1.0 if _exact_match_normalized(expected, actual) else 0.0
            )

        # Fuzzy match
        if self.config.use_fuzzy_match:
            results["fuzzy_ratio"] = _fuzzy_match_ratio(expected, actual)
            results["fuzzy_token_sort"] = _fuzzy_match_token_sort(expected, actual)
            results["fuzzy_partial"] = _fuzzy_match_partial(expected, actual)
            results["fuzzy_above_threshold"] = (
                1.0 if results["fuzzy_ratio"] >= self.config.fuzzy_threshold else 0.0
            )

        # Levenshtein
        if self.config.use_levenshtein:
            results["levenshtein_normalized"] = _normalized_levenshtein(expected, actual)

        # Numerical accuracy
        if self.config.use_numerical:
            results["numerical_accuracy"] = _numerical_accuracy(expected, actual)

        # Entity coverage
        if self.config.use_entity_coverage:
            results["entity_coverage"] = _entity_coverage(expected, actual)

        # Fact checking
        if self.config.use_fact_check:
            fact_result = _check_key_facts(expected, actual)
            results["fact_key_coverage"] = fact_result["coverage"]
            results["fact_score"] = fact_result["score"]

        # Contradiction detection
        if self.config.use_contradiction:
            contra = _contradiction_check(expected, actual)
            results["contradiction_score"] = contra["score"]
            results["contradiction_count"] = float(contra["contradictions_found"])

        # Structural accuracy
        if self.config.use_structural:
            results["json_accuracy"] = _json_accuracy(expected, actual)
            results["list_accuracy"] = _list_accuracy(expected, actual)

        # Composite
        weights = self.config.composite_weights
        composite_sum = 0.0
        weight_sum = 0.0
        for key, w in weights.items():
            if key in results:
                composite_sum += w * results[key]
                weight_sum += w
        results["composite"] = composite_sum / weight_sum if weight_sum > 0 else 0.0

        return results

    def score_batch(
        self,
        pairs: List[Tuple[Optional[str], str]],
    ) -> List[Dict[str, float]]:
        """Score a batch of (expected, actual) pairs."""
        return [self.score_detailed(e or "", a) for e, a in pairs]

    def is_accurate(
        self,
        expected: str,
        actual: str,
        threshold: float = 0.8,
    ) -> bool:
        """Quick check if accuracy meets threshold."""
        return self.score(expected, actual) >= threshold

    def explain(
        self,
        expected: str,
        actual: str,
    ) -> Dict[str, Any]:
        """Generate detailed explanation of accuracy scoring."""
        details = self.score_detailed(expected, actual)
        fact_result = _check_key_facts(expected, actual)
        contra = _contradiction_check(expected, actual)

        return {
            "scores": details,
            "fuzzy_match_detail": {
                "ratio": _fuzzy_match_ratio(expected, actual),
                "token_sort": _fuzzy_match_token_sort(expected, actual),
                "partial": _fuzzy_match_partial(expected, actual),
            },
            "levenshtein_distance": _levenshtein_distance(
                _normalize_answer(expected), _normalize_answer(actual)
            ),
            "fact_check": fact_result,
            "contradictions": contra,
            "numerical_expected": _extract_numbers(expected),
            "numerical_actual": _extract_numbers(actual),
            "entities_expected": _extract_entities(expected),
            "entities_actual": _extract_entities(actual),
        }


# ── Standalone metric functions ────────────────────────────────────────


def accuracy_score(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone composite accuracy score."""
    return AccuracyMetric().score(expected, actual, context)


def accuracy_exact(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone exact match score."""
    if expected is None:
        return 0.0
    return 1.0 if _exact_match(expected, actual) else 0.0


def accuracy_fuzzy(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone fuzzy match ratio."""
    if expected is None:
        return 0.0
    return _fuzzy_match_ratio(expected, actual)


def accuracy_levenshtein(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone normalized Levenshtein score."""
    if expected is None:
        return 0.0
    return _normalized_levenshtein(expected, actual)


def accuracy_numerical(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone numerical accuracy score."""
    if expected is None:
        return 0.0
    return _numerical_accuracy(expected, actual)


def accuracy_entities(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone entity coverage score."""
    if expected is None:
        return 0.0
    return _entity_coverage(expected, actual)


def accuracy_contradiction(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone contradiction-free score."""
    if expected is None:
        return 1.0
    return _contradiction_check(expected, actual)["score"]


def accuracy_structural(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone structural (JSON) accuracy score."""
    if expected is None:
        return 0.0
    return _json_accuracy(expected, actual)


def register_all_accuracy_metrics(
    pipeline: Any,
    prefix: str = "accuracy",
    weights: Optional[Dict[str, float]] = None,
) -> None:
    """Register all accuracy metric functions with a pipeline."""
    default_weights = {
        f"{prefix}.composite": 0.25,
        f"{prefix}.exact": 0.15,
        f"{prefix}.fuzzy": 0.15,
        f"{prefix}.levenshtein": 0.10,
        f"{prefix}.numerical": 0.10,
        f"{prefix}.entities": 0.10,
        f"{prefix}.contradiction": 0.10,
        f"{prefix}.structural": 0.05,
    }
    w = weights or default_weights

    metric_map = {
        f"{prefix}.composite": accuracy_score,
        f"{prefix}.exact": accuracy_exact,
        f"{prefix}.fuzzy": accuracy_fuzzy,
        f"{prefix}.levenshtein": accuracy_levenshtein,
        f"{prefix}.numerical": accuracy_numerical,
        f"{prefix}.entities": accuracy_entities,
        f"{prefix}.contradiction": accuracy_contradiction,
        f"{prefix}.structural": accuracy_structural,
    }

    for name, fn in metric_map.items():
        pipeline.register_metric(name, fn, weight=w.get(name, 0.1))
