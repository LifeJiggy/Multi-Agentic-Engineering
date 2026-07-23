"""Task-to-skill matching for the Multi-Agent Engineering System.

This module provides skill matching functionality including keyword matching,
semantic matching, trigger pattern matching, skill scoring and ranking,
and multi-skill recommendations.
"""

from __future__ import annotations

import logging
import math
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import (
    SkillDefinition,
    SkillStatus,
    SkillTrigger,
    TriggerType,
)

logger = logging.getLogger(__name__)


# --- Matching Results ---

@dataclass
class MatchResult:
    """Result of matching a task against a skill."""
    skill: SkillDefinition
    score: float
    match_type: str
    matched_triggers: List[str] = field(default_factory=list)
    matched_keywords: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def skill_id(self) -> str:
        """Get the matched skill's ID."""
        return self.skill.skill_id

    @property
    def skill_name(self) -> str:
        """Get the matched skill's name."""
        return self.skill.metadata.name

    def to_dict(self) -> Dict[str, Any]:
        """Serialize match result to dictionary."""
        return {
            "skill_id": self.skill_id,
            "skill_name": self.skill_name,
            "score": self.score,
            "match_type": self.match_type,
            "matched_triggers": self.matched_triggers,
            "matched_keywords": self.matched_keywords,
            "metadata": self.metadata,
        }


# --- Keyword Extractor ---

class KeywordExtractor:
    """Extract keywords from task descriptions for matching."""

    STOP_WORDS: Set[str] = {
        "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "shall", "can", "to", "of", "in", "for",
        "on", "with", "at", "by", "from", "as", "into", "through", "during",
        "before", "after", "above", "below", "between", "out", "off", "over",
        "under", "again", "further", "then", "once", "here", "there", "when",
        "where", "why", "how", "all", "each", "every", "both", "few", "more",
        "most", "other", "some", "such", "no", "nor", "not", "only", "own",
        "same", "so", "than", "too", "very", "just", "because", "but", "and",
        "or", "if", "while", "that", "this", "it", "its", "they", "them",
        "their", "what", "which", "who", "whom", "these", "those", "i", "me",
        "my", "we", "us", "our", "you", "your", "he", "him", "his", "she",
        "her", "about", "up", "also", "however", "therefore", "thus",
    }

    def __init__(self, min_word_length: int = 2, max_keywords: int = 50):
        """Initialize the keyword extractor."""
        self._min_word_length = min_word_length
        self._max_keywords = max_keywords

    def extract(self, text: str) -> List[str]:
        """Extract keywords from text."""
        text = text.lower()
        words = re.findall(r'\b[a-z0-9]+\b', text)

        keywords = []
        seen = set()

        for word in words:
            if (
                word in self.STOP_WORDS
                or len(word) < self._min_word_length
                or word in seen
            ):
                continue

            seen.add(word)
            keywords.append(word)

            if len(keywords) >= self._max_keywords:
                break

        return keywords

    def extract_phrases(self, text: str, max_phrases: int = 20) -> List[str]:
        """Extract meaningful phrases from text."""
        text_lower = text.lower()
        phrases = []

        bigram_pattern = re.compile(r'\b(\w+\s+\w+)\b')
        for match in bigram_pattern.finditer(text_lower):
            phrase = match.group(1)
            words = phrase.split()
            if not any(w in self.STOP_WORDS for w in words):
                phrases.append(phrase)

        seen = set()
        unique_phrases = []
        for phrase in phrases:
            if phrase not in seen:
                seen.add(phrase)
                unique_phrases.append(phrase)
                if len(unique_phrases) >= max_phrases:
                    break

        return unique_phrases


# --- TF-IDF Scorer ---

class TFIDFScorer:
    """Compute TF-IDF scores for keyword matching."""

    def __init__(self):
        """Initialize the TF-IDF scorer."""
        self._document_freq: Dict[str, int] = defaultdict(int)
        self._total_documents = 0
        self._fitted = False

    def fit(self, documents: List[List[str]]) -> None:
        """Fit the scorer on a corpus of documents."""
        self._document_freq.clear()
        self._total_documents = len(documents)

        for doc in documents:
            unique_words = set(doc)
            for word in unique_words:
                self._document_freq[word] += 1

        self._fitted = True

    def compute_tf(self, keywords: List[str]) -> Dict[str, float]:
        """Compute term frequency for keywords."""
        tf = defaultdict(float)
        total = len(keywords) if keywords else 1

        for word in keywords:
            tf[word] += 1.0 / total

        return dict(tf)

    def compute_idf(self, keywords: List[str]) -> Dict[str, float]:
        """Compute inverse document frequency for keywords."""
        idf = {}
        for word in keywords:
            df = self._document_freq.get(word, 0)
            if df > 0:
                idf[word] = math.log(self._total_documents / df)
            else:
                idf[word] = math.log(self._total_documents + 1)
        return idf

    def score(
        self,
        query_keywords: List[str],
        document_keywords: List[str],
    ) -> float:
        """Compute TF-IDF similarity between query and document."""
        if not query_keywords or not document_keywords:
            return 0.0

        query_tf = self.compute_tf(query_keywords)
        doc_tf = self.compute_tf(document_keywords)

        all_words = set(query_keywords + document_keywords)
        idf = self.compute_idf(list(all_words))

        query_vec = {w: query_tf.get(w, 0.0) * idf.get(w, 0.0) for w in all_words}
        doc_vec = {w: doc_tf.get(w, 0.0) * idf.get(w, 0.0) for w in all_words}

        dot_product = sum(query_vec[w] * doc_vec[w] for w in all_words)
        query_norm = math.sqrt(sum(v ** 2 for v in query_vec.values()))
        doc_norm = math.sqrt(sum(v ** 2 for v in doc_vec.values()))

        if query_norm == 0 or doc_norm == 0:
            return 0.0

        return dot_product / (query_norm * doc_norm)


# --- Trigger Matcher ---

class TriggerMatcher:
    """Match tasks against skill triggers with scoring."""

    TRIGGER_WEIGHTS = {
        TriggerType.EXACT: 1.0,
        TriggerType.KEYWORD: 0.8,
        TriggerType.REGEX: 0.9,
        TriggerType.PATTERN: 0.7,
        TriggerType.SEMANTIC: 0.6,
        TriggerType.GLOB: 0.5,
    }

    def __init__(self):
        """Initialize the trigger matcher."""
        self._pattern_cache: Dict[str, re.Pattern] = {}

    def match(
        self,
        task: str,
        triggers: List[SkillTrigger],
    ) -> Tuple[float, List[str]]:
        """Match task against triggers. Returns (score, matched_patterns)."""
        if not triggers:
            return 0.0, []

        total_score = 0.0
        matched = []
        max_possible = 0.0

        for trigger in triggers:
            weight = self.TRIGGER_WEIGHTS.get(trigger.trigger_type, 0.5)
            max_possible += weight

            if trigger.matches(task):
                total_score += weight
                matched.append(trigger.pattern)

        if max_possible > 0:
            normalized_score = total_score / max_possible
        else:
            normalized_score = 0.0

        return normalized_score, matched

    def match_single(
        self,
        task: str,
        trigger: SkillTrigger,
    ) -> Tuple[bool, float]:
        """Match task against a single trigger. Returns (matched, score)."""
        weight = self.TRIGGER_WEIGHTS.get(trigger.trigger_type, 0.5)
        matched = trigger.matches(task)
        return matched, weight if matched else 0.0


# --- Semantic Similarity ---

class SemanticSimilarity:
    """Compute semantic similarity between text strings using simple heuristics."""

    WORD_SIMILARITIES: Dict[Tuple[str, str], float] = {
        ("code", "coding"): 0.9,
        ("code", "programming"): 0.85,
        ("bug", "error"): 0.8,
        ("bug", "issue"): 0.75,
        ("fix", "repair"): 0.9,
        ("fix", "resolve"): 0.85,
        ("test", "testing"): 0.95,
        ("test", "validation"): 0.7,
        ("review", "audit"): 0.75,
        ("review", "analysis"): 0.65,
        ("deploy", "deployment"): 0.95,
        ("deploy", "release"): 0.8,
        ("refactor", "restructure"): 0.85,
        ("refactor", "rewrite"): 0.7,
        ("optimize", "improve"): 0.8,
        ("optimize", "enhance"): 0.75,
        ("document", "documentation"): 0.95,
        ("document", "docs"): 0.9,
        ("security", "secure"): 0.9,
        ("security", "safety"): 0.7,
        ("api", "endpoint"): 0.75,
        ("api", "interface"): 0.7,
        ("database", "db"): 0.9,
        ("database", "data"): 0.6,
        ("frontend", "ui"): 0.75,
        ("frontend", "client"): 0.6,
        ("backend", "server"): 0.75,
        ("backend", "api"): 0.6,
        ("debug", "troubleshoot"): 0.85,
        ("debug", "investigate"): 0.7,
        ("performance", "speed"): 0.8,
        ("performance", "latency"): 0.75,
        ("performance", "optimization"): 0.85,
        ("search", "find"): 0.85,
        ("search", "lookup"): 0.8,
        ("create", "build"): 0.85,
        ("create", "generate"): 0.8,
        ("delete", "remove"): 0.9,
        ("delete", "clean"): 0.7,
        ("update", "modify"): 0.85,
        ("update", "change"): 0.8,
        ("validate", "verify"): 0.9,
        ("validate", "check"): 0.8,
    }

    def __init__(self):
        """Initialize semantic similarity scorer."""
        self._cache: Dict[Tuple[str, str], float] = {}

    def similarity(self, text1: str, text2: str) -> float:
        """Compute semantic similarity between two texts."""
        cache_key = (text1.lower(), text2.lower())
        if cache_key in self._cache:
            return self._cache[cache_key]

        words1 = set(text1.lower().split())
        words2 = set(text2.lower().split())

        if not words1 or not words2:
            return 0.0

        overlap = words1 & words2
        jaccard = len(overlap) / len(words1 | words2) if words1 | words2 else 0.0

        semantic_score = self._compute_semantic_score(words1, words2)

        score = 0.6 * jaccard + 0.4 * semantic_score
        self._cache[cache_key] = score
        return score

    def _compute_semantic_score(
        self,
        words1: Set[str],
        words2: Set[str],
    ) -> float:
        """Compute semantic similarity score based on word relationships."""
        if not words1 or not words2:
            return 0.0

        total_sim = 0.0
        pairs_checked = 0

        for w1 in words1:
            for w2 in words2:
                if w1 == w2:
                    total_sim += 1.0
                else:
                    sim = self._get_word_similarity(w1, w2)
                    total_sim += sim
                pairs_checked += 1

        return total_sim / pairs_checked if pairs_checked > 0 else 0.0

    def _get_word_similarity(self, word1: str, word2: str) -> float:
        """Get similarity between two words."""
        pair = tuple(sorted([word1, word2]))
        if pair in self.WORD_SIMILARITIES:
            return self.WORD_SIMILARITIES[pair]

        if word1.startswith(word2) or word2.startswith(word1):
            shorter = min(len(word1), len(word2))
            longer = max(len(word1), len(word2))
            return shorter / longer * 0.8

        return 0.0


# --- Skill Scorer ---

class SkillScorer:
    """Score skills against tasks using multiple scoring strategies."""

    def __init__(
        self,
        keyword_weight: float = 0.3,
        trigger_weight: float = 0.3,
        semantic_weight: float = 0.2,
        description_weight: float = 0.2,
    ):
        """Initialize the skill scorer."""
        self._keyword_weight = keyword_weight
        self._trigger_weight = trigger_weight
        self._semantic_weight = semantic_weight
        self._description_weight = description_weight

        self._keyword_extractor = KeywordExtractor()
        self._trigger_matcher = TriggerMatcher()
        self._semantic_similarity = SemanticSimilarity()
        self._tfidf = TFIDFScorer()

    def fit(self, skills: List[SkillDefinition]) -> None:
        """Fit the scorer on a collection of skills."""
        documents = []
        for skill in skills:
            keywords = self._keyword_extractor.extract(
                f"{skill.metadata.name} {skill.metadata.description} {skill.instructions}"
            )
            documents.append(keywords)
        self._tfidf.fit(documents)

    def score(
        self,
        task: str,
        skill: SkillDefinition,
        context: Optional[Dict[str, Any]] = None,
    ) -> float:
        """Score a skill against a task."""
        scores = {}

        scores["keyword"] = self._score_keyword(task, skill)
        scores["trigger"] = self._score_trigger(task, skill)
        scores["semantic"] = self._score_semantic(task, skill)
        scores["description"] = self._score_description(task, skill)

        if context:
            context_score = self._score_context(task, skill, context)
            total_weight = (
                self._keyword_weight
                + self._trigger_weight
                + self._semantic_weight
                + self._description_weight
                + 0.1
            )
            final_score = (
                scores["keyword"] * self._keyword_weight
                + scores["trigger"] * self._trigger_weight
                + scores["semantic"] * self._semantic_weight
                + scores["description"] * self._description_weight
                + context_score * 0.1
            ) / total_weight
        else:
            total_weight = (
                self._keyword_weight
                + self._trigger_weight
                + self._semantic_weight
                + self._description_weight
            )
            final_score = (
                scores["keyword"] * self._keyword_weight
                + scores["trigger"] * self._trigger_weight
                + scores["semantic"] * self._semantic_weight
                + scores["description"] * self._description_weight
            ) / total_weight

        return min(max(final_score, 0.0), 1.0)

    def _score_keyword(self, task: str, skill: SkillDefinition) -> float:
        """Score based on keyword overlap."""
        task_keywords = self._keyword_extractor.extract(task)
        skill_text = f"{skill.metadata.name} {skill.metadata.description} {skill.instructions}"
        skill_keywords = self._keyword_extractor.extract(skill_text)

        if not task_keywords or not skill_keywords:
            return 0.0

        overlap = set(task_keywords) & set(skill_keywords)
        return len(overlap) / max(len(task_keywords), 1)

    def _score_trigger(self, task: str, skill: SkillDefinition) -> float:
        """Score based on trigger matching."""
        score, _ = self._trigger_matcher.match(task, skill.triggers)
        return score

    def _score_semantic(self, task: str, skill: SkillDefinition) -> float:
        """Score based on semantic similarity."""
        skill_text = f"{skill.metadata.name} {skill.metadata.description}"
        return self._semantic_similarity.similarity(task, skill_text)

    def _score_description(self, task: str, skill: SkillDefinition) -> float:
        """Score based on description similarity."""
        return self._semantic_similarity.similarity(task, skill.metadata.description)

    def _score_context(
        self,
        task: str,
        skill: SkillDefinition,
        context: Dict[str, Any],
    ) -> float:
        """Score based on context information."""
        score = 0.0
        factors = 0

        if "tags" in context:
            context_tags = set(context["tags"])
            skill_tags = skill.tags
            if context_tags and skill_tags:
                overlap = context_tags & skill_tags
                score += len(overlap) / max(len(context_tags), 1)
                factors += 1

        if "language" in context:
            lang = context["language"].lower()
            if lang in skill.metadata.description.lower():
                score += 1.0
            factors += 1

        if "domain" in context:
            domain = context["domain"].lower()
            if domain in skill.metadata.description.lower():
                score += 1.0
            factors += 1

        return score / factors if factors > 0 else 0.0


# --- Skill Matcher ---

class SkillMatcher:
    """Main skill matching engine that finds relevant skills for tasks."""

    def __init__(
        self,
        min_score: float = 0.1,
        max_results: int = 10,
    ):
        """Initialize the skill matcher."""
        self._min_score = min_score
        self._max_results = max_results
        self._scorer = SkillScorer()
        self._keyword_extractor = KeywordExtractor()
        self._skills: Dict[str, SkillDefinition] = {}
        self._match_cache: Dict[str, List[MatchResult]] = {}

    def set_skills(self, skills: List[SkillDefinition]) -> None:
        """Set the collection of skills to match against."""
        self._skills = {s.skill_id: s for s in skills}
        self._scorer.fit(skills)
        self._match_cache.clear()
        logger.info(f"Skill matcher configured with {len(skills)} skills")

    def add_skill(self, skill: SkillDefinition) -> None:
        """Add a single skill to the matcher."""
        self._skills[skill.skill_id] = skill
        self._match_cache.clear()

    def remove_skill(self, skill_id: str) -> bool:
        """Remove a skill from the matcher."""
        if skill_id in self._skills:
            del self._skills[skill_id]
            self._match_cache.clear()
            return True
        return False

    def find_matching_skills(
        self,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        limit: Optional[int] = None,
    ) -> List[MatchResult]:
        """Find skills matching the task, returning scored results."""
        limit = limit or self._max_results

        cache_key = f"{task}:{hash(frozenset(context.items()) if context else '')}"
        if cache_key in self._match_cache:
            return self._match_cache[cache_key][:limit]

        results: List[MatchResult] = []

        for skill in self._skills.values():
            if skill.status != SkillStatus.ACTIVE:
                continue

            score = self._scorer.score(task, skill, context)

            if score >= self._min_score:
                matched_triggers = self._get_matched_triggers(task, skill)
                matched_keywords = self._get_matched_keywords(task, skill)

                result = MatchResult(
                    skill=skill,
                    score=score,
                    match_type=self._determine_match_type(score, matched_triggers, matched_keywords),
                    matched_triggers=matched_triggers,
                    matched_keywords=matched_keywords,
                )
                results.append(result)

        results.sort(key=lambda r: r.score, reverse=True)
        results = results[:limit]

        self._match_cache[cache_key] = results
        return results

    def _get_matched_triggers(self, task: str, skill: SkillDefinition) -> List[str]:
        """Get list of matched trigger patterns."""
        matched = []
        for trigger in skill.triggers:
            if trigger.matches(task):
                matched.append(trigger.pattern)
        return matched

    def _get_matched_keywords(self, task: str, skill: SkillDefinition) -> List[str]:
        """Get list of matched keywords."""
        task_keywords = set(self._keyword_extractor.extract(task))
        skill_text = f"{skill.metadata.name} {skill.metadata.description}"
        skill_keywords = set(self._keyword_extractor.extract(skill_text))
        return list(task_keywords & skill_keywords)

    def _determine_match_type(
        self,
        score: float,
        matched_triggers: List[str],
        matched_keywords: List[str],
    ) -> str:
        """Determine the primary match type."""
        if matched_triggers:
            return "trigger"
        if score > 0.7:
            return "strong_keyword"
        if matched_keywords:
            return "keyword"
        return "semantic"

    def get_top_skill(
        self,
        task: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> Optional[MatchResult]:
        """Get the single best matching skill."""
        results = self.find_matching_skills(task, context, limit=1)
        return results[0] if results else None

    def get_skill_recommendations(
        self,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        max_recommendations: int = 5,
    ) -> List[MatchResult]:
        """Get skill recommendations with explanations."""
        results = self.find_matching_skills(task, context, limit=max_recommendations)

        for result in results:
            result.metadata["recommendation_reason"] = self._generate_recommendation_reason(
                task, result
            )

        return results

    def _generate_recommendation_reason(
        self,
        task: str,
        result: MatchResult,
    ) -> str:
        """Generate a human-readable recommendation reason."""
        reasons = []

        if result.matched_triggers:
            reasons.append(
                f"Matches trigger patterns: {', '.join(result.matched_triggers[:3])}"
            )

        if result.matched_keywords:
            reasons.append(
                f"Shares keywords: {', '.join(result.matched_keywords[:5])}"
            )

        if result.score > 0.8:
            reasons.append("Strong semantic match with task description")
        elif result.score > 0.5:
            reasons.append("Moderate match with task requirements")

        return "; ".join(reasons) if reasons else "General skill applicability"

    def find_complementary_skills(
        self,
        task: str,
        primary_skill_id: str,
        max_results: int = 3,
    ) -> List[MatchResult]:
        """Find skills that complement a primary skill for a task."""
        primary = self._skills.get(primary_skill_id)
        if not primary:
            return []

        results = self.find_matching_skills(task, limit=max_results * 2)
        complementary = [
            r for r in results
            if r.skill_id != primary_skill_id
            and not self._has_overlap(primary, r.skill)
        ]

        return complementary[:max_results]

    def _has_overlap(self, skill1: SkillDefinition, skill2: SkillDefinition) -> bool:
        """Check if two skills have significant overlap."""
        tags1 = skill1.tags
        tags2 = skill2.tags

        if tags1 and tags2:
            overlap = tags1 & tags2
            if len(overlap) > len(tags1) * 0.5:
                return True

        triggers1 = {t.pattern for t in skill1.triggers}
        triggers2 = {t.pattern for t in skill2.triggers}
        if triggers1 & triggers2:
            return True

        return False

    def clear_cache(self) -> None:
        """Clear the match cache."""
        self._match_cache.clear()

    def get_statistics(self) -> Dict[str, Any]:
        """Get matcher statistics."""
        return {
            "total_skills": len(self._skills),
            "active_skills": sum(
                1 for s in self._skills.values()
                if s.status == SkillStatus.ACTIVE
            ),
            "cache_size": len(self._match_cache),
            "min_score": self._min_score,
            "max_results": self._max_results,
        }


# --- Multi-Skill Recommender ---

class MultiSkillRecommender:
    """Recommend combinations of skills for complex tasks."""

    def __init__(self, matcher: SkillMatcher):
        """Initialize the recommender."""
        self._matcher = matcher

    def recommend_combination(
        self,
        task: str,
        context: Optional[Dict[str, Any]] = None,
        max_skills: int = 3,
        min_diversity: float = 0.3,
    ) -> List[List[MatchResult]]:
        """Recommend skill combinations for a task."""
        all_matches = self._matcher.find_matching_skills(
            task, context, limit=max_skills * 3
        )

        if not all_matches:
            return []

        combinations = self._generate_combinations(
            all_matches, max_skills, min_diversity
        )

        scored_combinations = self._score_combinations(combinations, task)
        scored_combinations.sort(key=lambda c: c[1], reverse=True)

        return [combo for combo, _ in scored_combinations[:5]]

    def _generate_combinations(
        self,
        matches: List[MatchResult],
        max_size: int,
        min_diversity: float,
    ) -> List[List[MatchResult]]:
        """Generate valid skill combinations."""
        combinations = []

        for size in range(1, min(max_size + 1, len(matches) + 1)):
            for i in range(len(matches)):
                combo = [matches[i]]
                for j in range(i + 1, len(matches)):
                    if len(combo) >= size:
                        break
                    if self._is_diverse_enough(combo, matches[j], min_diversity):
                        combo.append(matches[j])
                if len(combo) >= 1:
                    combinations.append(combo)

        return combinations

    def _is_diverse_enough(
        self,
        existing: List[MatchResult],
        candidate: MatchResult,
        min_diversity: float,
    ) -> bool:
        """Check if adding a candidate maintains diversity."""
        for match in existing:
            if match.skill_id == candidate.skill_id:
                return False

            overlap = match.skill.tags & candidate.skill.tags
            if match.skill.tags and candidate.skill.tags:
                diversity = 1.0 - len(overlap) / max(len(match.skill.tags), 1)
                if diversity < min_diversity:
                    return False

        return True

    def _score_combinations(
        self,
        combinations: List[List[MatchResult]],
        task: str,
    ) -> List[Tuple[List[MatchResult], float]]:
        """Score skill combinations."""
        scored = []

        for combo in combinations:
            score = sum(r.score for r in combo) / len(combo)

            coverage = self._compute_coverage(combo, task)
            diversity = self._compute_diversity(combo)

            final_score = 0.5 * score + 0.3 * coverage + 0.2 * diversity
            scored.append((combo, final_score))

        return scored

    def _compute_coverage(self, combo: List[MatchResult], task: str) -> float:
        """Compute how well a combination covers the task."""
        all_keywords = set()
        for match in combo:
            all_keywords.update(match.matched_keywords)

        extractor = KeywordExtractor()
        task_keywords = set(extractor.extract(task))

        if not task_keywords:
            return 0.0

        return len(all_keywords & task_keywords) / len(task_keywords)

    def _compute_diversity(self, combo: List[MatchResult]) -> float:
        """Compute diversity score for a combination."""
        if len(combo) <= 1:
            return 1.0

        all_tags = set()
        tag_sets = []
        for match in combo:
            tags = match.skill.tags
            all_tags.update(tags)
            tag_sets.append(tags)

        if not all_tags:
            return 1.0

        unique_tags = set()
        for tags in tag_sets:
            unique_tags.update(tags)

        return len(unique_tags) / (len(all_tags) + 1)


# --- Module Exports ---

__all__ = [
    "MatchResult",
    "KeywordExtractor",
    "TFIDFScorer",
    "TriggerMatcher",
    "SemanticSimilarity",
    "SkillScorer",
    "SkillMatcher",
    "MultiSkillRecommender",
]
