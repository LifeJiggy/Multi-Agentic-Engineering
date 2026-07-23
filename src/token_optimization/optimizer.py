"""Prompt optimization for the Multi-Agent Engineering System.

Provides token-saving rewrites, redundancy detection, prompt compression,
few-shot optimization, and token efficiency scoring.
"""

from __future__ import annotations

import logging
import re
import threading
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


class OptimizationStrategy(Enum):
    """Available prompt optimization strategies."""

    REDUNDANCY_REMOVAL = "redundancy_removal"
    COMPRESSION = "compression"
    FEW_SHOT_OPTIMIZATION = "few_shot_optimization"
    INSTRUCTION_CONDENSING = "instruction_condensing"
    STRUCTURAL = "structural"
    FULL = "full"


@dataclass
class OptimizationResult:
    """Outcome of a prompt optimization operation."""

    original: str
    optimized: str
    original_tokens: int
    optimized_tokens: int
    strategy: OptimizationStrategy
    savings_pct: float
    timestamp: datetime = field(default_factory=datetime.utcnow)
    changes: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def tokens_saved(self) -> int:
        return self.original_tokens - self.optimized_tokens

    @property
    def compression_ratio(self) -> float:
        if self.original_tokens == 0:
            return 1.0
        return self.optimized_tokens / self.original_tokens


@dataclass
class RedundancyReport:
    """Detected redundancy patterns in text."""

    duplicate_phrases: List[Tuple[str, int]]
    repeated_sentences: List[Tuple[str, int]]
    filler_words: List[Tuple[str, int]]
    total_filler_tokens: int
    total_duplicate_tokens: int
    severity: str  # low, medium, high


@dataclass
class FewShotCandidate:
    """A candidate few-shot example with quality metrics."""

    index: int
    text: str
    token_count: int
    relevance_score: float
    diversity_score: float
    combined_score: float
    is_selected: bool = False


@dataclass
class EfficiencyScore:
    """Token efficiency score for a prompt."""

    overall_score: float  # 0-100
    information_density: float  # tokens of content / total tokens
    redundancy_ratio: float  # fraction of redundant content
    compression_potential: float  # estimated achievable compression
    structural_efficiency: float  # well-structured = higher
    rating: str  # poor, fair, good, excellent
    suggestions: List[str] = field(default_factory=list)


FILLER_WORDS: Set[str] = {
    "very", "really", "quite", "basically", "actually", "just",
    "simply", "literally", "absolutely", "totally", "completely",
    "entirely", "definitely", "certainly", "obviously", "clearly",
    "obviously", "essentially", "fundamentally", "principally",
    "please", "kindly", "note that", "it should be noted that",
    "it is important to", "it is worth noting that",
    "in order to", "for the purpose of",
    "with regard to", "in relation to",
    "as a matter of fact", "in point of fact",
    "due to the fact that", "owing to the fact that",
    "at this point in time", "currently",
    "in the event that", "should it happen that",
    "on a regular basis", "regularly",
    "in the near future", "soon",
    "at the present time", "now",
    "in close proximity to", "near",
}

CONDENSE_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bplease\s+", re.I), ""),
    (re.compile(r"\bkindly\s+", re.I), ""),
    (re.compile(r"\bcan you\s+", re.I), ""),
    (re.compile(r"\bcould you\s+", re.I), ""),
    (re.compile(r"\bwould you\s+", re.I), ""),
    (re.compile(r"\bi would like you to\s+", re.I), ""),
    (re.compile(r"\bi want you to\s+", re.I), ""),
    (re.compile(r"\byou should\s+", re.I), ""),
    (re.compile(r"\bmake sure to\s+", re.I), ""),
    (re.compile(r"\bensure that\s+", re.I), ""),
    (re.compile(r"\bit is important that\s+", re.I), ""),
    (re.compile(r"\bnote that\s+", re.I), ""),
    (re.compile(r"\bremember that\s+", re.I), ""),
    (re.compile(r"\bdo not forget to\s+", re.I), ""),
    (re.compile(r"\bwhen you are done\s+", re.I), ""),
    (re.compile(r"\bafter you have finished\s+", re.I), ""),
    (re.compile(r"\bthe following is\s+", re.I), ""),
    (re.compile(r"\bhere is\s+", re.I), ""),
    (re.compile(r"\bas follows\s*", re.I), ""),
    (re.compile(r"\bin order to\s+", re.I), "to "),
    (re.compile(r"\bfor the purpose of\s+", re.I), "to "),
    (re.compile(r"\bwith regard to\s+", re.I), "about "),
    (re.compile(r"\bin the event that\s+", re.I), "if "),
    (re.compile(r"\bdue to the fact that\s+", re.I), "because "),
    (re.compile(r"\bat this point in time\s+", re.I), "now "),
    (re.compile(r"\bat the present time\s+", re.I), "now "),
    (re.compile(r"\bin close proximity to\s+", re.I), "near "),
    (re.compile(r"\bon a regular basis\s+", re.I), "regularly "),
    (re.compile(r"\bin the near future\s+", re.I), "soon "),
]


class PromptOptimizer:
    """Optimizes prompts to reduce token usage while preserving meaning.

    Supports redundancy removal, structural compression, instruction
    condensing, few-shot example selection, and efficiency scoring.
    Thread-safe.
    """

    def __init__(
        self,
        token_counter: Optional[Callable[[str], int]] = None,
        max_optimization_history: int = 500,
    ) -> None:
        self._token_counter = token_counter or self._default_token_count
        self._lock = threading.RLock()
        self._history: deque[OptimizationResult] = deque(
            maxlen=max_optimization_history
        )
        logger.info("PromptOptimizer initialized")

    # ---- Main optimization API ----

    def optimize(
        self,
        text: str,
        strategy: OptimizationStrategy = OptimizationStrategy.FULL,
        target_reduction_pct: float = 20.0,
        preserve_keywords: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> OptimizationResult:
        """Optimize a prompt using the specified strategy.

        Args:
            text: The prompt text to optimize.
            strategy: Which optimization strategy to apply.
            target_reduction_pct: Target percentage of tokens to remove.
            preserve_keywords: Keywords that should never be removed.
            **kwargs: Extra arguments forwarded to specific strategies.

        Returns:
            OptimizationResult with the optimized text.
        """
        original_tokens = self._token_counter(text)
        preserve_set = set(kw.lower() for kw in (preserve_keywords or []))

        dispatch = {
            OptimizationStrategy.REDUNDANCY_REMOVAL: self._optimize_redundancy,
            OptimizationStrategy.COMPRESSION: self._optimize_compression,
            OptimizationStrategy.FEW_SHOT_OPTIMIZATION: self._optimize_few_shot,
            OptimizationStrategy.INSTRUCTION_CONDENSING: self._optimize_instructions,
            OptimizationStrategy.STRUCTURAL: self._optimize_structural,
            OptimizationStrategy.FULL: self._optimize_full,
        }
        handler = dispatch.get(strategy, self._optimize_full)
        optimized, changes = handler(text, preserve_set, **kwargs)

        optimized_tokens = self._token_counter(optimized)
        savings_pct = (
            ((original_tokens - optimized_tokens) / original_tokens * 100)
            if original_tokens > 0
            else 0.0
        )
        result = OptimizationResult(
            original=text,
            optimized=optimized,
            original_tokens=original_tokens,
            optimized_tokens=optimized_tokens,
            strategy=strategy,
            savings_pct=savings_pct,
            changes=changes,
            metadata={"target_reduction_pct": target_reduction_pct},
        )
        with self._lock:
            self._history.append(result)
        logger.info(
            "Optimized prompt: %d -> %d tokens (%.1f%% saved) via %s",
            original_tokens,
            optimized_tokens,
            savings_pct,
            strategy.value,
        )
        return result

    def batch_optimize(
        self,
        texts: List[str],
        strategy: OptimizationStrategy = OptimizationStrategy.FULL,
        preserve_keywords: Optional[List[str]] = None,
    ) -> List[OptimizationResult]:
        """Optimize multiple prompts in one call."""
        return [
            self.optimize(
                text,
                strategy=strategy,
                preserve_keywords=preserve_keywords,
            )
            for text in texts
        ]

    # ---- Redundancy detection ----

    def detect_redundancy(self, text: str) -> RedundancyReport:
        """Analyze *text* for redundancy patterns."""
        words = text.lower().split()
        word_freq = Counter(words)

        filler_hits: List[Tuple[str, int]] = []
        for filler in FILLER_WORDS:
            if " " in filler:
                count = text.lower().count(filler)
            else:
                count = word_freq.get(filler, 0)
            if count > 0:
                filler_hits.append((filler, count))

        sentences = self._split_sentences(text)
        sentence_freq: Counter[str] = Counter()
        for sent in sentences:
            normalized = re.sub(r"\s+", " ", sent.strip().lower())
            sentence_freq[normalized] += 1
        repeated = [(s, c) for s, c in sentence_freq.items() if c > 1]

        phrase_freq: Counter[str] = Counter()
        for n in range(3, min(8, len(words) + 1)):
            for i in range(len(words) - n + 1):
                phrase = " ".join(words[i : i + n])
                phrase_freq[phrase] += 1
        dup_phrases = [(p, c) for p, c in phrase_freq.most_common(20) if c > 1]

        filler_tokens = sum(
            self._token_counter(f) * c for f, c in filler_hits
        )
        dup_tokens = sum(
            self._token_counter(p) * (c - 1) for p, c in dup_phrases
        )
        total_tokens = self._token_counter(text)
        redundancy_pct = (filler_tokens + dup_tokens) / total_tokens * 100 if total_tokens > 0 else 0

        if redundancy_pct > 30:
            severity = "high"
        elif redundancy_pct > 15:
            severity = "medium"
        else:
            severity = "low"

        return RedundancyReport(
            duplicate_phrases=dup_phrases,
            repeated_sentences=repeated,
            filler_words=filler_hits,
            total_filler_tokens=filler_tokens,
            total_duplicate_tokens=dup_tokens,
            severity=severity,
        )

    def remove_filler(self, text: str) -> str:
        """Remove filler words and phrases from text."""
        result = text
        for pattern, replacement in CONDENSE_PATTERNS:
            result = pattern.sub(replacement, result)
        result = re.sub(r"\s{2,}", " ", result).strip()
        return result

    def remove_duplicates(self, text: str) -> str:
        """Remove exact duplicate sentences from text."""
        sentences = self._split_sentences(text)
        seen: Set[str] = set()
        unique: List[str] = []
        for sent in sentences:
            normalized = re.sub(r"\s+", " ", sent.strip().lower())
            if normalized not in seen:
                seen.add(normalized)
                unique.append(sent)
        return " ".join(unique)

    # ---- Efficiency scoring ----

    def score_efficiency(self, text: str) -> EfficiencyScore:
        """Score the token efficiency of a prompt on a 0-100 scale."""
        tokens = self._token_counter(text)
        report = self.detect_redundancy(text)

        redundancy_ratio = (
            (report.total_filler_tokens + report.total_duplicate_tokens) / tokens
            if tokens > 0
            else 0.0
        )

        unique_words = len(set(text.lower().split()))
        total_words = len(text.split())
        information_density = unique_words / total_words if total_words > 0 else 1.0

        compression_potential = min(redundancy_ratio * 1.5, 0.8)

        structural_score = self._structural_score(text)

        density_score = information_density * 40
        redundancy_penalty = redundancy_ratio * 30
        structural_bonus = structural_score * 20
        base_score = max(0, min(100, 50 + density_score - redundancy_penalty + structural_bonus))

        suggestions: List[str] = []
        if redundancy_ratio > 0.1:
            suggestions.append(
                f"Remove filler words and duplicate phrases to save "
                f"~{int(redundancy_ratio * 100)}% of tokens"
            )
        if information_density < 0.4:
            suggestions.append(
                "Increase information density by using more specific "
                "vocabulary and removing vague qualifiers"
            )
        if structural_score < 0.5:
            suggestions.append(
                "Improve structure with numbered lists or bullet points "
                "for instructions"
            )
        if tokens > 2000:
            suggestions.append(
                "Consider breaking this prompt into smaller, focused "
                "sub-prompts"
            )

        if base_score >= 80:
            rating = "excellent"
        elif base_score >= 60:
            rating = "good"
        elif base_score >= 40:
            rating = "fair"
        else:
            rating = "poor"

        return EfficiencyScore(
            overall_score=base_score,
            information_density=information_density,
            redundancy_ratio=redundancy_ratio,
            compression_potential=compression_potential,
            structural_efficiency=structural_score,
            rating=rating,
            suggestions=suggestions,
        )

    # ---- Few-shot optimization ----

    def optimize_few_shot_examples(
        self,
        instruction: str,
        examples: List[str],
        max_examples: int = 3,
        token_budget: Optional[int] = None,
    ) -> List[FewShotCandidate]:
        """Select the best few-shot examples within a token budget.

        Ranks examples by a combined score of relevance (keyword
        overlap with the instruction) and diversity (distance from
        already-selected examples).
        """
        instruction_tokens = self._token_counter(instruction)
        budget = token_budget or 4000
        remaining_budget = budget - instruction_tokens

        candidates: List[FewShotCandidate] = []
        for i, example in enumerate(examples):
            tokens = self._token_counter(example)
            relevance = self._relevance_score(instruction, example)
            candidates.append(
                FewShotCandidate(
                    index=i,
                    text=example,
                    token_count=tokens,
                    relevance_score=relevance,
                    diversity_score=0.0,
                    combined_score=relevance,
                )
            )

        selected: List[FewShotCandidate] = []
        remaining = list(range(len(candidates)))

        for _ in range(min(max_examples, len(candidates))):
            if not remaining:
                break
            best_idx = -1
            best_score = -1.0
            best_tokens = 0
            for idx in remaining:
                c = candidates[idx]
                if c.token_count > remaining_budget:
                    continue
                diversity = self._diversity_score(
                    c.text, [s.text for s in selected]
                )
                c.diversity_score = diversity
                c.combined_score = c.relevance_score * 0.6 + diversity * 0.4
                if c.combined_score > best_score:
                    best_score = c.combined_score
                    best_idx = idx
                    best_tokens = c.token_count
            if best_idx == -1:
                break
            candidates[best_idx].is_selected = True
            selected.append(candidates[best_idx])
            remaining_budget -= best_tokens
            remaining.remove(best_idx)

        for idx in remaining:
            candidates[idx].is_selected = False

        return candidates

    # ---- Strategy implementations ----

    def _optimize_redundancy(
        self, text: str, preserve: Set[str], **kwargs: Any
    ) -> Tuple[str, List[str]]:
        changes: List[str] = []
        result = text
        report = self.detect_redundancy(result)

        if report.repeated_sentences:
            before = result
            result = self.remove_duplicates(result)
            if result != before:
                changes.append(
                    f"Removed {len(report.repeated_sentences)} duplicate sentences"
                )

        if report.filler_words:
            before_tokens = self._token_counter(result)
            for filler, count in report.filler_words:
                if filler.lower() in preserve:
                    continue
                result = self.remove_filler(result)
            after_tokens = self._token_counter(result)
            if after_tokens < before_tokens:
                changes.append(
                    f"Removed filler words, saved {before_tokens - after_tokens} tokens"
                )

        return result, changes

    def _optimize_compression(
        self, text: str, preserve: Set[str], **kwargs: Any
    ) -> Tuple[str, List[str]]:
        changes: List[str] = []
        result = text

        result = re.sub(r"\n{3,}", "\n\n", result)
        result = re.sub(r"[ \t]{2,}", " ", result)
        result = re.sub(r",\s*,", ",", result)
        changes.append("Collapsed excessive whitespace and empty lines")

        sentences = self._split_sentences(result)
        merged: List[str] = []
        i = 0
        while i < len(sentences):
            current = sentences[i]
            while (
                i + 1 < len(sentences)
                and self._sentences_mergeable(current, sentences[i + 1])
            ):
                i += 1
                current = self._merge_sentences(current, sentences[i])
            merged.append(current)
            i += 1
        if len(merged) < len(sentences):
            changes.append(
                f"Merged {len(sentences) - len(merged)} sentence pairs"
            )
        result = " ".join(merged)

        return result, changes

    def _optimize_few_shot(
        self, text: str, preserve: Set[str], **kwargs: Any
    ) -> Tuple[str, List[str]]:
        changes: List[str] = []
        parts = self._split_instruction_examples(text)
        instruction = parts["instruction"]
        examples = parts["examples"]
        if not examples:
            return text, changes

        max_examples = kwargs.get("max_examples", 3)
        candidates = self.optimize_few_shot_examples(
            instruction, examples, max_examples=max_examples
        )
        selected = [c.text for c in candidates if c.is_selected]
        if len(selected) < len(examples):
            changes.append(
                f"Selected {len(selected)}/{len(examples)} few-shot examples"
            )
        result = instruction
        if selected:
            result += "\n\nExamples:\n" + "\n\n".join(selected)
        return result, changes

    def _optimize_instructions(
        self, text: str, preserve: Set[str], **kwargs: Any
    ) -> Tuple[str, List[str]]:
        changes: List[str] = []
        result = text

        for pattern, replacement in CONDENSE_PATTERNS:
            new_result = pattern.sub(replacement, result)
            if new_result != result:
                changes.append(f"Condensed instruction: {pattern.pattern[:40]}...")
                result = new_result

        lines = result.split("\n")
        condensed_lines: List[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped.startswith(("#", "##", "###")):
                condensed_lines.append(stripped)
                continue
            if stripped.startswith(("-", "*", "•")):
                condensed_lines.append(stripped)
                continue
            condensed_lines.append(stripped)
        result = "\n".join(condensed_lines)
        result = re.sub(r"\n{3,}", "\n\n", result).strip()

        return result, changes

    def _optimize_structural(
        self, text: str, preserve: Set[str], **kwargs: Any
    ) -> Tuple[str, List[str]]:
        changes: List[str] = []
        result = text

        lines = result.split("\n")
        if len(lines) > 10 and not any(l.strip().startswith(("#", "-")) for l in lines):
            numbered = self._auto_number_instructions(result)
            if numbered != result:
                result = numbered
                changes.append("Auto-structured as numbered list")

        paragraphs = result.split("\n\n")
        if len(paragraphs) > 3:
            condensed = []
            for p in paragraphs:
                p = re.sub(r"\n", " ", p.strip())
                p = re.sub(r"\s{2,}", " ", p)
                condensed.append(p)
            result = "\n\n".join(condensed)
            changes.append("Condensed multi-line paragraphs")

        return result, changes

    def _optimize_full(
        self, text: str, preserve: Set[str], **kwargs: Any
    ) -> Tuple[str, List[str]]:
        all_changes: List[str] = []
        result = text

        result, changes = self._optimize_redundancy(result, preserve)
        all_changes.extend(changes)

        result, changes = self._optimize_instructions(result, preserve)
        all_changes.extend(changes)

        result, changes = self._optimize_compression(result, preserve)
        all_changes.extend(changes)

        result, changes = self._optimize_structural(result, preserve)
        all_changes.extend(changes)

        return result, all_changes

    # ---- Helper methods ----

    def _split_sentences(self, text: str) -> List[str]:
        raw = re.split(r"(?<=[.!?])\s+", text.strip())
        return [s.strip() for s in raw if s.strip()]

    def _structural_score(self, text: str) -> float:
        score = 0.0
        lines = text.split("\n")
        has_headers = any(re.match(r"^#{1,6}\s", l) for l in lines)
        has_lists = any(re.match(r"^\s*[-*•]\s", l) or re.match(r"^\s*\d+[.)]\s", l) for l in lines)
        has_numbering = bool(re.search(r"\d+[.)]\s", text))
        if has_headers:
            score += 0.35
        if has_lists:
            score += 0.35
        if has_numbering:
            score += 0.15
        avg_line_len = len(text) / max(len(lines), 1)
        if avg_line_len < 100:
            score += 0.15
        return min(score, 1.0)

    @staticmethod
    def _sentences_mergeable(a: str, b: str) -> bool:
        a_lower = a.strip().lower()
        b_lower = b.strip().lower()
        if a_lower.endswith("and") or a_lower.endswith("or"):
            return True
        if b_lower.startswith("and ") or b_lower.startswith("or "):
            return True
        if len(a) < 30 and len(b) < 30:
            return True
        return False

    @staticmethod
    def _merge_sentences(a: str, b: str) -> str:
        a_stripped = a.rstrip()
        b_stripped = b.lstrip()
        if a_stripped.endswith((",", "and", "or")):
            return a_stripped + " " + b_stripped
        return a_stripped + " " + b_stripped

    def _relevance_score(self, instruction: str, example: str) -> float:
        inst_words = set(instruction.lower().split())
        example_words = set(example.lower().split())
        inst_words -= {"the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
                        "have", "has", "had", "do", "does", "did", "will", "would", "could",
                        "should", "may", "might", "can", "shall", "to", "of", "in", "for",
                        "on", "with", "at", "by", "from", "as", "into", "about", "this",
                        "that", "these", "those", "it", "its", "if", "then", "else", "and",
                        "or", "not", "but"}
        example_words -= inst_words & example_words
        if not inst_words:
            return 0.5
        overlap = len(inst_words & example_words)
        return min(overlap / len(inst_words), 1.0)

    def _diversity_score(self, text: str, existing: List[str]) -> float:
        if not existing:
            return 1.0
        text_words = set(text.lower().split())
        max_similarity = 0.0
        for ex in existing:
            ex_words = set(ex.lower().split())
            if not text_words or not ex_words:
                continue
            intersection = text_words & ex_words
            union = text_words | ex_words
            sim = len(intersection) / len(union) if union else 0.0
            max_similarity = max(max_similarity, sim)
        return 1.0 - max_similarity

    def _auto_number_instructions(self, text: str) -> str:
        lines = text.split("\n")
        numbered: List[str] = []
        counter = 1
        for line in lines:
            stripped = line.strip()
            if stripped:
                if re.match(r"^\d+[.)]\s", stripped):
                    numbered.append(stripped)
                else:
                    numbered.append(f"{counter}. {stripped}")
                    counter += 1
            else:
                numbered.append("")
        return "\n".join(numbered)

    def _split_instruction_examples(self, text: str) -> Dict[str, Any]:
        example_markers = [
            "examples:",
            "example:",
            "here are examples:",
            "few-shot examples:",
            "demonstrations:",
        ]
        text_lower = text.lower()
        for marker in example_markers:
            idx = text_lower.find(marker)
            if idx >= 0:
                instruction = text[:idx].strip()
                examples_text = text[idx + len(marker) :].strip()
                examples = [
                    e.strip()
                    for e in re.split(r"\n\s*\n", examples_text)
                    if e.strip()
                ]
                return {"instruction": instruction, "examples": examples}
        return {"instruction": text, "examples": []}

    @staticmethod
    def _default_token_count(text: str) -> int:
        if not text:
            return 0
        char_based = len(text) / 3.8
        word_based = len(text.split()) * 1.3
        return max(1, int((char_based + word_based) / 2))

    # ---- History ----

    def get_history(
        self,
        strategy: Optional[OptimizationStrategy] = None,
        limit: int = 50,
    ) -> List[OptimizationResult]:
        with self._lock:
            results: List[OptimizationResult] = []
            for r in reversed(self._history):
                if strategy and r.strategy != strategy:
                    continue
                results.append(r)
                if len(results) >= limit:
                    break
            return results

    def clear_history(self) -> int:
        with self._lock:
            count = len(self._history)
            self._history.clear()
            return count


def optimize_prompt(
    text: str,
    target_tokens: Optional[int] = None,
    strategy: OptimizationStrategy = OptimizationStrategy.FULL,
    token_counter: Optional[Callable[[str], int]] = None,
) -> str:
    """Convenience function for one-shot prompt optimization.

    Returns the optimized text string.
    """
    optimizer = PromptOptimizer(token_counter=token_counter)
    if target_tokens:
        original_tokens = optimizer._token_counter(text)
        if original_tokens <= target_tokens:
            return text
        result = optimizer.optimize(text, strategy=strategy)
        return result.optimized
    result = optimizer.optimize(text, strategy=strategy)
    return result.optimized


def detect_and_report(text: str) -> RedundancyReport:
    """Convenience function for redundancy analysis."""
    optimizer = PromptOptimizer()
    return optimizer.detect_redundancy(text)


def score_prompt(text: str) -> EfficiencyScore:
    """Convenience function for efficiency scoring."""
    optimizer = PromptOptimizer()
    return optimizer.score_efficiency(text)
