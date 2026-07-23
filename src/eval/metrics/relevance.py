"""Relevance scoring metrics.

Provides semantic similarity, keyword overlap, BLEU, and ROUGE scores
for evaluating output relevance against expected content.
"""

from __future__ import annotations

import logging
import math
import re
import string
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


# ── Text preprocessing ─────────────────────────────────────────────────


def _normalize_text(text: str, lowercase: bool = True, strip_punct: bool = False) -> str:
    """Normalize text for comparison."""
    text = re.sub(r"\s+", " ", text.strip())
    if lowercase:
        text = text.lower()
    if strip_punct:
        text = text.translate(str.maketrans("", "", string.punctuation))
    return text


def _tokenize(text: str) -> List[str]:
    """Simple whitespace + punctuation tokenizer."""
    text = _normalize_text(text, lowercase=True, strip_punct=True)
    return text.split() if text else []


def _ngrams(tokens: Sequence[str], n: int) -> List[Tuple[str, ...]]:
    """Generate n-grams from a token sequence."""
    return [tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)]


def _compute_bleu(
    reference: List[str], hypothesis: List[str], max_n: int = 4
) -> Dict[str, float]:
    """Compute BLEU score with individual n-gram precisions."""
    if not hypothesis:
        return {"bleu": 0.0, "precisions": [0.0] * max_n, "brevity_penalty": 0.0}

    precisions: List[float] = []
    for n in range(1, max_n + 1):
        ref_ngrams = Counter(_ngrams(reference, n))
        hyp_ngrams = Counter(_ngrams(hypothesis, n))
        clipped = sum(
            min(count, ref_ngrams.get(ng, 0)) for ng, count in hyp_ngrams.items()
        )
        total = sum(hyp_ngrams.values())
        precisions.append(clipped / total if total > 0 else 0.0)

    # Geometric mean of precisions (with smoothing for zero precisions)
    nonzero = [p for p in precisions if p > 0]
    if len(nonzero) < max_n:
        avg_precision = 0.0
    else:
        log_avg = sum(math.log(p) for p in nonzero) / len(nonzero)
        avg_precision = math.exp(log_avg)

    # Brevity penalty
    ref_len = len(reference)
    hyp_len = len(hypothesis)
    if hyp_len == 0:
        bp = 0.0
    elif hyp_len >= ref_len:
        bp = 1.0
    else:
        bp = math.exp(1.0 - ref_len / hyp_len)

    return {
        "bleu": bp * avg_precision,
        "precisions": precisions,
        "brevity_penalty": bp,
    }


def _compute_rouge_l(reference: List[str], hypothesis: List[str]) -> Dict[str, float]:
    """Compute ROUGE-L (longest common subsequence) F1."""
    if not reference or not hypothesis:
        return {"rouge_l_precision": 0.0, "rouge_l_recall": 0.0, "rouge_l_f1": 0.0}

    # LCS length via dynamic programming
    m, n = len(reference), len(hypothesis)
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            if reference[i - 1] == hypothesis[j - 1]:
                dp[i][j] = dp[i - 1][j - 1] + 1
            else:
                dp[i][j] = max(dp[i - 1][j], dp[i][j - 1])
    lcs_len = dp[m][n]

    precision = lcs_len / n if n > 0 else 0.0
    recall = lcs_len / m if m > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

    return {
        "rouge_l_precision": precision,
        "rouge_l_recall": recall,
        "rouge_l_f1": f1,
    }


def _compute_rouge_n(
    reference: List[str], hypothesis: List[str], n: int
) -> Dict[str, float]:
    """Compute ROUGE-N precision, recall, F1."""
    ref_ngrams = Counter(_ngrams(reference, n))
    hyp_ngrams = Counter(_ngrams(hypothesis, n))

    overlap = sum(
        min(count, ref_ngrams.get(ng, 0)) for ng, count in hyp_ngrams.items()
    )
    ref_total = sum(ref_ngrams.values())
    hyp_total = sum(hyp_ngrams.values())

    precision = overlap / hyp_total if hyp_total > 0 else 0.0
    recall = overlap / ref_total if ref_total > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

    return {"precision": precision, "recall": recall, "f1": f1}


# ── TF-IDF similarity ─────────────────────────────────────────────────


def _tfidf_similarity(text_a: str, text_b: str) -> float:
    """Approximate TF-IDF cosine similarity without external dependencies."""
    tokens_a = _tokenize(text_a)
    tokens_b = _tokenize(text_b)
    if not tokens_a or not tokens_b:
        return 0.0

    # Build pseudo-IDF from the two documents combined
    all_tokens = tokens_a + tokens_b
    doc_freq: Dict[str, int] = Counter()
    for token in set(tokens_a):
        doc_freq[token] += 1
    for token in set(tokens_b):
        doc_freq[token] += 1

    num_docs = 2.0
    idf: Dict[str, float] = {}
    for token, freq in doc_freq.items():
        idf[token] = math.log(num_docs / (1 + freq)) + 1.0

    def _tfidf_vector(tokens: List[str]) -> Dict[str, float]:
        tf = Counter(tokens)
        total = len(tokens)
        return {
            tok: (count / total) * idf.get(tok, 1.0)
            for tok, count in tf.items()
        }

    vec_a = _tfidf_vector(tokens_a)
    vec_b = _tfidf_vector(tokens_b)

    # Cosine similarity
    dot = sum(vec_a.get(k, 0) * vec_b.get(k, 0) for k in set(vec_a) | set(vec_b))
    mag_a = math.sqrt(sum(v * v for v in vec_a.values()))
    mag_b = math.sqrt(sum(v * v for v in vec_b.values()))
    if mag_a == 0 or mag_b == 0:
        return 0.0
    return dot / (mag_a * mag_b)


# ── Keyword overlap ────────────────────────────────────────────────────


def _keyword_overlap(
    reference: str,
    hypothesis: str,
    stop_words: Optional[Set[str]] = None,
) -> Dict[str, float]:
    """Compute keyword overlap metrics between reference and hypothesis."""
    default_stops = {
        "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "shall", "can", "to", "of", "in", "for",
        "on", "with", "at", "by", "from", "as", "into", "through", "during",
        "before", "after", "above", "below", "between", "and", "but", "or",
        "not", "no", "nor", "so", "yet", "both", "either", "neither", "each",
        "every", "all", "any", "few", "more", "most", "other", "some", "such",
        "than", "too", "very", "just", "about", "also", "it", "its", "this",
        "that", "these", "those", "i", "me", "my", "we", "our", "you", "your",
        "he", "him", "his", "she", "her", "they", "them", "their",
    }
    stops = stop_words if stop_words is not None else default_stops

    def _keywords(text: str) -> Set[str]:
        tokens = _tokenize(text)
        return {t for t in tokens if t not in stops and len(t) > 1}

    ref_kw = _keywords(reference)
    hyp_kw = _keywords(hypothesis)

    if not ref_kw and not hyp_kw:
        return {"precision": 1.0, "recall": 1.0, "f1": 1.0, "overlap_ratio": 1.0}
    if not ref_kw or not hyp_kw:
        return {"precision": 0.0, "recall": 0.0, "f1": 0.0, "overlap_ratio": 0.0}

    overlap = ref_kw & hyp_kw
    precision = len(overlap) / len(hyp_kw) if hyp_kw else 0.0
    recall = len(overlap) / len(ref_kw) if ref_kw else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    union = ref_kw | hyp_kw
    overlap_ratio = len(overlap) / len(union) if union else 0.0

    return {
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "overlap_ratio": overlap_ratio,
    }


# ── Semantic similarity (lightweight) ──────────────────────────────────


def _semantic_similarity(text_a: str, text_b: str) -> float:
    """Compute semantic similarity using word overlap with synonym-like grouping.

    Uses a lightweight approach: character n-gram overlap at word level,
    combined with exact token overlap, to approximate semantic similarity.
    """
    tokens_a = set(_tokenize(text_a))
    tokens_b = set(_tokenize(text_b))

    if not tokens_a or not tokens_b:
        return 0.0

    # Exact overlap
    exact_overlap = tokens_a & tokens_b
    exact_score = len(exact_overlap) / len(tokens_a | tokens_b)

    # Prefix overlap (captures morphological similarity)
    prefix_len = min(4, min(min(len(t) for t in tokens_a | tokens_b), 4))
    if prefix_len > 1:
        prefixes_a = {t[:prefix_len] for t in tokens_a}
        prefixes_b = {t[:prefix_len] for t in tokens_b}
        prefix_overlap = prefixes_a & prefixes_b
        prefix_score = len(prefix_overlap) / len(prefixes_a | prefixes_b)
    else:
        prefix_score = 0.0

    # Weighted combination
    return 0.7 * exact_score + 0.3 * prefix_score


# ── Jaccard similarity ────────────────────────────────────────────────


def _jaccard_similarity(text_a: str, text_b: str) -> float:
    """Compute Jaccard similarity over token sets."""
    tokens_a = set(_tokenize(text_a))
    tokens_b = set(_tokenize(text_b))
    if not tokens_a and not tokens_b:
        return 1.0
    if not tokens_a or not tokens_b:
        return 0.0
    return len(tokens_a & tokens_b) / len(tokens_a | tokens_b)


# ── RelevanceMetric class ─────────────────────────────────────────────


@dataclass
class RelevanceScoringConfig:
    """Configuration for relevance scoring."""

    bleu_max_n: int = 4
    rouge_n_values: List[int] = field(default_factory=lambda: [1, 2])
    use_tfidf: bool = True
    use_keyword: bool = True
    use_semantic: bool = True
    use_bleu: bool = True
    use_rouge_l: bool = True
    use_rouge_n: bool = True
    use_jaccard: bool = True
    composite_weights: Dict[str, float] = field(default_factory=dict)
    stop_words: Optional[Set[str]] = None

    def __post_init__(self) -> None:
        if not self.composite_weights:
            self.composite_weights = {
                "tfidf": 0.25,
                "keyword_f1": 0.15,
                "semantic": 0.20,
                "bleu": 0.15,
                "rouge_l_f1": 0.25,
            }


class RelevanceMetric:
    """Comprehensive relevance scoring between expected and actual outputs.

    Provides individual sub-metrics (BLEU, ROUGE, TF-IDF, keyword overlap,
    semantic similarity, Jaccard) and a weighted composite relevance score.

    Usage:
        metric = RelevanceMetric()
        score = metric.score(expected, actual)
        details = metric.score_detailed(expected, actual)
    """

    def __init__(self, config: Optional[RelevanceScoringConfig] = None) -> None:
        self.config = config or RelevanceScoringConfig()
        logger.debug("RelevanceMetric initialized")

    def score(
        self,
        expected: Optional[str],
        actual: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Compute composite relevance score in [0, 1]."""
        if expected is None:
            logger.debug("No expected output; returning 0.0")
            return 0.0
        details = self.score_detailed(expected, actual, context)
        return details.get("composite", 0.0)

    def score_detailed(
        self,
        expected: str,
        actual: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, float]:
        """Compute all individual relevance sub-scores plus composite."""
        norm_expected = _normalize_text(expected)
        norm_actual = _normalize_text(actual)
        tokens_expected = _tokenize(expected)
        tokens_actual = _tokenize(actual)

        results: Dict[str, float] = {}

        # TF-IDF similarity
        if self.config.use_tfidf:
            results["tfidf"] = _tfidf_similarity(norm_expected, norm_actual)

        # Keyword overlap
        if self.config.use_keyword:
            kw = _keyword_overlap(norm_expected, norm_actual, self.config.stop_words)
            results["keyword_precision"] = kw["precision"]
            results["keyword_recall"] = kw["recall"]
            results["keyword_f1"] = kw["f1"]
            results["keyword_overlap_ratio"] = kw["overlap_ratio"]

        # Semantic similarity
        if self.config.use_semantic:
            results["semantic"] = _semantic_similarity(norm_expected, norm_actual)

        # Jaccard
        if self.config.use_jaccard:
            results["jaccard"] = _jaccard_similarity(norm_expected, norm_actual)

        # BLEU
        if self.config.use_bleu and tokens_expected:
            bleu = _compute_bleu(tokens_expected, tokens_actual, self.config.bleu_max_n)
            results["bleu"] = bleu["bleu"]
            for i, p in enumerate(bleu["precisions"]):
                results[f"bleu_{i+1}_gram"] = p
            results["bleu_brevity_penalty"] = bleu["brevity_penalty"]

        # ROUGE-L
        if self.config.use_rouge_l and tokens_expected:
            rl = _compute_rouge_l(tokens_expected, tokens_actual)
            results["rouge_l_precision"] = rl["rouge_l_precision"]
            results["rouge_l_recall"] = rl["rouge_l_recall"]
            results["rouge_l_f1"] = rl["rouge_l_f1"]

        # ROUGE-N
        if self.config.use_rouge_n and tokens_expected:
            for n in self.config.rouge_n_values:
                rn = _compute_rouge_n(tokens_expected, tokens_actual, n)
                results[f"rouge_{n}_precision"] = rn["precision"]
                results[f"rouge_{n}_recall"] = rn["recall"]
                results[f"rouge_{n}_f1"] = rn["f1"]

        # Composite score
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

    def batch_composite(
        self,
        pairs: List[Tuple[Optional[str], str]],
    ) -> List[float]:
        """Return composite scores for a batch of pairs."""
        return [self.score(e, a) for e, a in pairs]

    def explain(
        self,
        expected: str,
        actual: str,
    ) -> Dict[str, Any]:
        """Generate a human-readable explanation of the relevance score."""
        details = self.score_detailed(expected, actual)
        tokens_exp = _tokenize(expected)
        tokens_act = _tokenize(actual)
        overlap_tokens = set(tokens_exp) & set(tokens_act)
        missing = set(tokens_exp) - set(tokens_act)
        extra = set(tokens_act) - set(tokens_exp)

        return {
            "scores": details,
            "expected_tokens": len(tokens_exp),
            "actual_tokens": len(tokens_act),
            "overlap_tokens": sorted(overlap_tokens),
            "missing_tokens": sorted(missing),
            "extra_tokens": sorted(extra),
            "token_overlap_ratio": (
                len(overlap_tokens) / len(set(tokens_exp) | set(tokens_act))
                if (set(tokens_exp) | set(tokens_act))
                else 1.0
            ),
        }


# ── Standalone metric functions (for pipeline integration) ─────────────


def relevance_score(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone relevance score function for pipeline registration."""
    return RelevanceMetric().score(expected, actual, context)


def relevance_score_tfidf(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone TF-IDF similarity score."""
    if expected is None:
        return 0.0
    return _tfidf_similarity(_normalize_text(expected), _normalize_text(actual))


def relevance_score_bleu(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone BLEU score."""
    if expected is None:
        return 0.0
    return _compute_bleu(_tokenize(expected), _tokenize(actual))["bleu"]


def relevance_score_rouge_l(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone ROUGE-L F1 score."""
    if expected is None:
        return 0.0
    return _compute_rouge_l(_tokenize(expected), _tokenize(actual))["rouge_l_f1"]


def relevance_score_keyword(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone keyword overlap F1 score."""
    if expected is None:
        return 0.0
    return _keyword_overlap(
        _normalize_text(expected), _normalize_text(actual)
    )["f1"]


def relevance_score_semantic(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone semantic similarity score."""
    if expected is None:
        return 0.0
    return _semantic_similarity(_normalize_text(expected), _normalize_text(actual))


def relevance_score_jaccard(
    expected: Optional[str],
    actual: str,
    context: Optional[Dict[str, Any]] = None,
) -> float:
    """Standalone Jaccard similarity score."""
    if expected is None:
        return 0.0
    return _jaccard_similarity(_normalize_text(expected), _normalize_text(actual))


def register_all_relevance_metrics(
    pipeline: Any,
    prefix: str = "relevance",
    weights: Optional[Dict[str, float]] = None,
) -> None:
    """Register all relevance metric functions with a pipeline."""
    default_weights = {
        f"{prefix}.composite": 0.30,
        f"{prefix}.tfidf": 0.15,
        f"{prefix}.bleu": 0.10,
        f"{prefix}.rouge_l": 0.15,
        f"{prefix}.keyword_f1": 0.10,
        f"{prefix}.semantic": 0.10,
        f"{prefix}.jaccard": 0.10,
    }
    w = weights or default_weights

    metric_map = {
        f"{prefix}.composite": relevance_score,
        f"{prefix}.tfidf": relevance_score_tfidf,
        f"{prefix}.bleu": relevance_score_bleu,
        f"{prefix}.rouge_l": relevance_score_rouge_l,
        f"{prefix}.keyword_f1": relevance_score_keyword,
        f"{prefix}.semantic": relevance_score_semantic,
        f"{prefix}.jaccard": relevance_score_jaccard,
    }

    for name, fn in metric_map.items():
        pipeline.register_metric(name, fn, weight=w.get(name, 0.1))
