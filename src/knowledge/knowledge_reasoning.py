"""
Knowledge Reasoning Module

Provides inference capabilities, implication chains, contradiction detection,
and knowledge completion for the knowledge base.
"""

from __future__ import annotations

import logging
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from .base import KnowledgeEntry, KnowledgeType, KnowledgeRelation

logger = logging.getLogger(__name__)


class InferenceType(Enum):
    """Types of inference operations."""
    DEDUCTIVE = "deductive"
    INDUCTIVE = "inductive"
    ABDUCTIVE = "abductive"
    ANALOGICAL = "analogical"
    CAUSAL = "causal"
    TEMPORAL = "temporal"


class ContradictionType(Enum):
    """Types of knowledge contradictions."""
    DIRECT = "direct"
    IMPLICIT = "implicit"
    TEMPORAL = "temporal"
    CONTEXTUAL = "contextual"
    LOGICAL = "logical"


class ConfidencePropagation(Enum):
    """Methods for propagating confidence."""
    PRODUCT = "product"
    SUM_CAPPED = "sum_capped"
    MINIMUM = "minimum"
    AVERAGE = "average"
    BAYESIAN = "bayesian"


@dataclass
class InferenceRule:
    """A rule for making inferences."""
    rule_id: str
    name: str
    description: str
    premises: List[str]
    conclusion: str
    confidence: float
    inference_type: InferenceType
    enabled: bool = True
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "name": self.name,
            "description": self.description,
            "premises": self.premises,
            "conclusion": self.conclusion,
            "confidence": self.confidence,
            "inference_type": self.inference_type.value,
            "enabled": self.enabled,
            "metadata": self.metadata
        }


@dataclass
class InferenceResult:
    """Result of an inference operation."""
    inferred_entry: KnowledgeEntry
    inference_type: InferenceType
    supporting_evidence: List[str]
    confidence: float
    explanation: str
    rule_applied: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "inferred_id": self.inferred_entry.id,
            "inference_type": self.inference_type.value,
            "supporting_evidence": self.supporting_evidence,
            "confidence": self.confidence,
            "explanation": self.explanation,
            "rule_applied": self.rule_applied
        }


@dataclass
class Contradiction:
    """A detected contradiction between knowledge entries."""
    entry1_id: str
    entry2_id: str
    contradiction_type: ContradictionType
    description: str
    severity: float
    conflicting_fields: List[str]
    resolution_suggestion: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "entry1_id": self.entry1_id,
            "entry2_id": self.entry2_id,
            "contradiction_type": self.contradiction_type.value,
            "description": self.description,
            "severity": self.severity,
            "conflicting_fields": self.conflicting_fields,
            "resolution_suggestion": self.resolution_suggestion
        }


@dataclass
class ImplicationChain:
    """A chain of implications from premises to conclusion."""
    chain_id: str
    premises: List[str]
    intermediate_steps: List[str]
    conclusion: str
    total_confidence: float
    chain_length: int
    path: List[str]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chain_id": self.chain_id,
            "premises": self.premises,
            "intermediate_steps": self.intermediate_steps,
            "conclusion": self.conclusion,
            "total_confidence": self.total_confidence,
            "chain_length": self.chain_length,
            "path": self.path
        }


@dataclass
class ReasoningConfig:
    """Configuration for knowledge reasoning."""
    max_chain_length: int = 10
    min_confidence: float = 0.3
    propagation_method: ConfidencePropagation = ConfidencePropagation.PRODUCT
    enable_deduction: bool = True
    enable_induction: bool = True
    enable_abduction: bool = True
    enable_analogy: bool = True
    contradiction_threshold: float = 0.7
    auto_resolve_contradictions: bool = False
    max_inferences_per_query: int = 100
    enable_temporal_reasoning: bool = True


class KnowledgeReasoner:
    """
    Performs inference, detects contradictions, and completes knowledge.

    Provides capabilities for deductive, inductive, and abductive reasoning
    over the knowledge base.
    """

    def __init__(self, config: Optional[ReasoningConfig] = None):
        """
        Initialize KnowledgeReasoner.

        Args:
            config: Reasoning configuration. Uses defaults if not provided.
        """
        self.config = config or ReasoningConfig()
        self._rules: Dict[str, InferenceRule] = {}
        self._inference_cache: Dict[str, List[InferenceResult]] = {}
        self._contradiction_log: List[Contradiction] = []
        self._chain_counter: int = 0
        logger.info("KnowledgeReasoner initialized")

    def add_rule(self, rule: InferenceRule) -> None:
        """
        Add an inference rule.

        Args:
            rule: Inference rule to add
        """
        self._rules[rule.rule_id] = rule
        logger.debug("Added inference rule: %s", rule.rule_id)

    def remove_rule(self, rule_id: str) -> bool:
        """
        Remove an inference rule.

        Args:
            rule_id: Rule to remove

        Returns:
            True if removed, False if not found
        """
        if rule_id in self._rules:
            del self._rules[rule_id]
            logger.debug("Removed inference rule: %s", rule_id)
            return True
        return False

    def infer(
        self,
        entries: List[KnowledgeEntry],
        inference_type: Optional[InferenceType] = None
    ) -> List[InferenceResult]:
        """
        Perform inference from knowledge entries.

        Args:
            entries: Knowledge entries to reason from
            inference_type: Specific inference type (None for all enabled)

        Returns:
            List of inference results
        """
        results = []

        if inference_type is None or inference_type == InferenceType.DEDUCTIVE:
            if self.config.enable_deduction:
                results.extend(self._deductive_inference(entries))

        if inference_type is None or inference_type == InferenceType.INDUCTIVE:
            if self.config.enable_induction:
                results.extend(self._inductive_inference(entries))

        if inference_type is None or inference_type == InferenceType.ABDUCTIVE:
            if self.config.enable_abduction:
                results.extend(self._abductive_inference(entries))

        if inference_type is None or inference_type == InferenceType.ANALOGICAL:
            if self.config.enable_analogy:
                results.extend(self._analogical_inference(entries))

        results = [
            r for r in results
            if r.confidence >= self.config.min_confidence
        ]

        results.sort(key=lambda r: r.confidence, reverse=True)
        results = results[:self.config.max_inferences_per_query]

        logger.info(
            "Generated %d inferences from %d entries",
            len(results), len(entries)
        )

        return results

    def _deductive_inference(
        self, entries: List[KnowledgeEntry]
    ) -> List[InferenceResult]:
        """
        Perform deductive inference using rules.

        Args:
            entries: Knowledge entries to reason from

        Returns:
            List of inference results
        """
        results = []
        entry_map = {e.id: e for e in entries}
        applicable_rules = [
            r for r in self._rules.values()
            if r.enabled and r.inference_type == InferenceType.DEDUCTIVE
        ]

        for rule in applicable_rules:
            premises_met = all(
                pid in entry_map for pid in rule.premises
            )

            if premises_met:
                premise_entries = [entry_map[pid] for pid in rule.premises]
                combined_confidence = self._combine_confidences(
                    [e.confidence for e in premise_entries]
                )
                final_confidence = combined_confidence * rule.confidence

                if final_confidence >= self.config.min_confidence:
                    inferred_content = self._apply_rule(
                        rule, premise_entries
                    )

                    inferred_entry = KnowledgeEntry(
                        id=f"inferred_{rule.rule_id}_{len(results)}",
                        name=f"Inferred: {rule.name}",
                        type=KnowledgeType.FACT,
                        content=inferred_content,
                        metadata={
                            "inference_type": "deductive",
                            "rule_id": rule.rule_id,
                            "premises": rule.premises
                        },
                        relations=[],
                        created_at=datetime.now(),
                        updated_at=datetime.now(),
                        confidence=final_confidence
                    )

                    results.append(InferenceResult(
                        inferred_entry=inferred_entry,
                        inference_type=InferenceType.DEDUCTIVE,
                        supporting_evidence=rule.premises,
                        confidence=final_confidence,
                        explanation=f"Applied rule {rule.name}: {rule.description}",
                        rule_applied=rule.rule_id
                    ))

        return results

    def _inductive_inference(
        self, entries: List[KnowledgeEntry]
    ) -> List[InferenceResult]:
        """
        Perform inductive inference by finding patterns.

        Args:
            entries: Knowledge entries to reason from

        Returns:
            List of inference results
        """
        results = []

        type_groups: Dict[KnowledgeType, List[KnowledgeEntry]] = defaultdict(list)
        for entry in entries:
            type_groups[entry.type].append(entry)

        for ktype, group in type_groups.items():
            if len(group) < 3:
                continue

            common_patterns = self._find_common_patterns(group)

            for pattern in common_patterns:
                confidence = self._calculate_pattern_confidence(
                    pattern, group
                )

                if confidence >= self.config.min_confidence:
                    inferred_entry = KnowledgeEntry(
                        id=f"inductive_{ktype.value}_{len(results)}",
                        name=f"Inductive Pattern: {pattern['name']}",
                        type=KnowledgeType.PATTERN,
                        content=pattern['description'],
                        metadata={
                            "inference_type": "inductive",
                            "pattern": pattern,
                            "sample_size": len(group)
                        },
                        relations=[],
                        created_at=datetime.now(),
                        updated_at=datetime.now(),
                        confidence=confidence
                    )

                    results.append(InferenceResult(
                        inferred_entry=inferred_entry,
                        inference_type=InferenceType.INDUCTIVE,
                        supporting_evidence=[e.id for e in group],
                        confidence=confidence,
                        explanation=f"Induced pattern from {len(group)} {ktype.value} entries"
                    ))

        return results

    def _abductive_inference(
        self, entries: List[KnowledgeEntry]
    ) -> List[InferenceResult]:
        """
        Perform abductive inference (best explanation).

        Args:
            entries: Knowledge entries to reason from

        Returns:
            List of inference results
        """
        results = []

        for entry in entries:
            possible_explanations = self._find_explanations(entry, entries)

            for explanation in possible_explanations:
                confidence = self._evaluate_explanation(
                    explanation, entry, entries
                )

                if confidence >= self.config.min_confidence:
                    inferred_entry = KnowledgeEntry(
                        id=f"abductive_{entry.id}_{len(results)}",
                        name=f"Explanation for: {entry.name}",
                        type=KnowledgeType.FACT,
                        content=explanation['content'],
                        metadata={
                            "inference_type": "abductive",
                            "explained_entry": entry.id,
                            "explanation_type": explanation['type']
                        },
                        relations=[],
                        created_at=datetime.now(),
                        updated_at=datetime.now(),
                        confidence=confidence
                    )

                    results.append(InferenceResult(
                        inferred_entry=inferred_entry,
                        inference_type=InferenceType.ABDUCTIVE,
                        supporting_evidence=[entry.id],
                        confidence=confidence,
                        explanation=f"Best explanation for {entry.name}: {explanation['description']}"
                    ))

        return results

    def _analogical_inference(
        self, entries: List[KnowledgeEntry]
    ) -> List[InferenceResult]:
        """
        Perform analogical inference between similar entries.

        Args:
            entries: Knowledge entries to reason from

        Returns:
            List of inference results
        """
        results = []
        similarities = self._find_analogies(entries)

        for source, target, similarity in similarities:
            if similarity < 0.7:
                continue

            properties_to_transfer = self._identify_transferable_properties(
                source, target
            )

            for prop in properties_to_transfer:
                confidence = similarity * 0.8

                if confidence >= self.config.min_confidence:
                    inferred_entry = KnowledgeEntry(
                        id=f"analogical_{source.id}_{target.id}_{len(results)}",
                        name=f"Analogy: {source.name} -> {target.name}",
                        type=KnowledgeType.FACT,
                        content=f"By analogy with {source.name}: {prop}",
                        metadata={
                            "inference_type": "analogical",
                            "source_entry": source.id,
                            "target_entry": target.id,
                            "similarity": similarity,
                            "property": prop
                        },
                        relations=[],
                        created_at=datetime.now(),
                        updated_at=datetime.now(),
                        confidence=confidence
                    )

                    results.append(InferenceResult(
                        inferred_entry=inferred_entry,
                        inference_type=InferenceType.ANALOGICAL,
                        supporting_evidence=[source.id, target.id],
                        confidence=confidence,
                        explanation=f"Transferred property from {source.name} to {target.name}"
                    ))

        return results

    def detect_contradictions(
        self,
        entries: List[KnowledgeEntry]
    ) -> List[Contradiction]:
        """
        Detect contradictions between knowledge entries.

        Args:
            entries: Entries to check for contradictions

        Returns:
            List of detected contradictions
        """
        contradictions = []

        for i, entry1 in enumerate(entries):
            for entry2 in entries[i + 1:]:
                contradiction = self._check_contradiction(entry1, entry2)
                if contradiction:
                    contradictions.append(contradiction)
                    self._contradiction_log.append(contradiction)

        if contradictions:
            logger.warning(
                "Detected %d contradictions", len(contradictions)
            )

        return contradictions

    def _check_contradiction(
        self,
        entry1: KnowledgeEntry,
        entry2: KnowledgeEntry
    ) -> Optional[Contradiction]:
        """
        Check for contradictions between two entries.

        Args:
            entry1: First entry
            entry2: Second entry

        Returns:
            Contradiction if found, None otherwise
        """
        if entry1.type != entry2.type:
            return None

        contradiction = self._check_direct_contradiction(entry1, entry2)
        if contradiction:
            return contradiction

        contradiction = self._check_implicit_contradiction(entry1, entry2)
        if contradiction:
            return contradiction

        contradiction = self._check_logical_contradiction(entry1, entry2)
        if contradiction:
            return contradiction

        return None

    def _check_direct_contradiction(
        self,
        entry1: KnowledgeEntry,
        entry2: KnowledgeEntry
    ) -> Optional[Contradiction]:
        """Check for direct contradictions."""
        if entry1.content == entry2.content:
            return None

        negation_patterns = [
            ("is", "is not"), ("can", "cannot"),
            ("will", "will not"), ("has", "has not"),
            ("true", "false"), ("yes", "no")
        ]

        for pos, neg in negation_patterns:
            if ((pos in entry1.content.lower() and neg in entry2.content.lower()) or
                (neg in entry1.content.lower() and pos in entry2.content.lower())):
                if self._calculate_similarity(
                    entry1.content, entry2.content
                ) > 0.6:
                    return Contradiction(
                        entry1_id=entry1.id,
                        entry2_id=entry2.id,
                        contradiction_type=ContradictionType.DIRECT,
                        description=f"Direct contradiction: '{pos}' vs '{neg}'",
                        severity=0.9,
                        conflicting_fields=["content"],
                        resolution_suggestion="Verify which statement is correct"
                    )

        return None

    def _check_implicit_contradiction(
        self,
        entry1: KnowledgeEntry,
        entry2: KnowledgeEntry
    ) -> Optional[Contradiction]:
        """Check for implicit contradictions via relations."""
        relations1 = {r.target_id: r for r in entry1.relations}
        relations2 = {r.target_id: r for r in entry2.relations}

        common_targets = set(relations1.keys()) & set(relations2.keys())

        for target_id in common_targets:
            r1 = relations1[target_id]
            r2 = relations2[target_id]

            if r1.relation_type != r2.relation_type:
                if self._are_opposite_relations(
                    r1.relation_type, r2.relation_type
                ):
                    return Contradiction(
                        entry1_id=entry1.id,
                        entry2_id=entry2.id,
                        contradiction_type=ContradictionType.IMPLICIT,
                        description=f"Opposite relations to {target_id}",
                        severity=0.7,
                        conflicting_fields=[f"relation:{target_id}"],
                        resolution_suggestion="Clarify the correct relationship"
                    )

        return None

    def _check_logical_contradiction(
        self,
        entry1: KnowledgeEntry,
        entry2: KnowledgeEntry
    ) -> Optional[Contradiction]:
        """Check for logical contradictions."""
        if entry1.type != KnowledgeType.RULE or entry2.type != KnowledgeType.RULE:
            return None

        conditions1 = entry1.metadata.get("conditions", [])
        conditions2 = entry2.metadata.get("conditions", [])

        if conditions1 and conditions2:
            if self._conditions_conflict(conditions1, conditions2):
                return Contradiction(
                    entry1_id=entry1.id,
                    entry2_id=entry2.id,
                    contradiction_type=ContradictionType.LOGICAL,
                    description="Conflicting rule conditions",
                    severity=0.8,
                    conflicting_fields=["conditions"],
                    resolution_suggestion="Resolve rule conflict"
                )

        return None

    def build_implication_chains(
        self,
        entries: List[KnowledgeEntry],
        start_id: str,
        max_depth: Optional[int] = None
    ) -> List[ImplicationChain]:
        """
        Build implication chains from a starting entry.

        Args:
            entries: Knowledge entries
            start_id: Starting entry ID
            max_depth: Maximum chain depth

        Returns:
            List of implication chains
        """
        max_depth = max_depth or self.config.max_chain_length
        entry_map = {e.id: e for e in entries}
        chains = []

        if start_id not in entry_map:
            return chains

        queue = deque([(start_id, [start_id], 1.0)])

        while queue:
            current_id, path, confidence = queue.popleft()

            if len(path) > max_depth:
                continue

            current_entry = entry_map.get(current_id)
            if not current_entry:
                continue

            implications = self._find_implications(
                current_entry, entries, path
            )

            for implied_id, implied_confidence in implications:
                if implied_id in path:
                    continue

                new_confidence = confidence * implied_confidence
                new_path = path + [implied_id]

                if new_confidence >= self.config.min_confidence:
                    chain = ImplicationChain(
                        chain_id=f"chain_{self._chain_counter}",
                        premises=[start_id],
                        intermediate_steps=path[1:-1] if len(path) > 2 else [],
                        conclusion=implied_id,
                        total_confidence=new_confidence,
                        chain_length=len(new_path),
                        path=new_path
                    )
                    chains.append(chain)
                    self._chain_counter += 1

                    queue.append((implied_id, new_path, new_confidence))

        chains.sort(key=lambda c: c.total_confidence, reverse=True)
        return chains

    def complete_knowledge(
        self,
        entries: List[KnowledgeEntry],
        completion_rules: Optional[List[InferenceRule]] = None
    ) -> List[KnowledgeEntry]:
        """
        Complete knowledge by inferring missing information.

        Args:
            entries: Existing knowledge entries
            completion_rules: Rules for completion

        Returns:
            List of newly inferred entries
        """
        completed = []

        missing_relations = self._find_missing_relations(entries)
        for entry_id, missing_type in missing_relations:
            inferred = self._infer_missing_relation(
                entry_id, missing_type, entries
            )
            if inferred:
                completed.append(inferred)

        incomplete_entries = [
            e for e in entries
            if e.confidence < 0.8 and len(e.content) < 100
        ]
        for entry in incomplete_entries:
            inferences = self.infer([entry], InferenceType.INDUCTIVE)
            for inf in inferences:
                if inf.confidence > entry.confidence:
                    completed.append(inf.inferred_entry)

        if completion_rules:
            for rule in completion_rules:
                inferences = self._apply_completion_rule(rule, entries)
                completed.extend([i.inferred_entry for i in inferences])

        logger.info("Completed %d new entries", len(completed))
        return completed

    def _combine_confidences(self, confidences: List[float]) -> float:
        """
        Combine multiple confidence scores.

        Args:
            confidences: List of confidence values

        Returns:
            Combined confidence value
        """
        if not confidences:
            return 0.0

        method = self.config.propagation_method

        if method == ConfidencePropagation.PRODUCT:
            result = 1.0
            for c in confidences:
                result *= c
            return result

        elif method == ConfidencePropagation.SUM_CAPPED:
            return min(1.0, sum(confidences))

        elif method == ConfidencePropagation.MINIMUM:
            return min(confidences)

        elif method == ConfidencePropagation.AVERAGE:
            return sum(confidences) / len(confidences)

        elif method == ConfidencePropagation.BAYESIAN:
            result = 1.0
            for c in confidences:
                result *= c
                result /= (result + (1 - c) * 0.5)
            return result

        return sum(confidences) / len(confidences)

    def _find_common_patterns(
        self, entries: List[KnowledgeEntry]
    ) -> List[Dict[str, Any]]:
        """Find common patterns in a group of entries."""
        patterns = []

        word_freq: Dict[str, int] = defaultdict(int)
        for entry in entries:
            words = entry.content.lower().split()
            for word in words:
                if len(word) > 3:
                    word_freq[word] += 1

        common_words = [
            word for word, count in word_freq.items()
            if count >= len(entries) * 0.5
        ]

        if common_words:
            patterns.append({
                "name": f"Common terminology: {', '.join(common_words[:5])}",
                "description": f"Entries share common terms: {', '.join(common_words[:10])}",
                "words": common_words
            })

        return patterns

    def _calculate_pattern_confidence(
        self, pattern: Dict[str, Any], entries: List[KnowledgeEntry]
    ) -> float:
        """Calculate confidence for a detected pattern."""
        words = pattern.get("words", [])
        if not entries:
            return 0.0

        coverage = len(words) / 10.0
        consistency = len(entries) / 10.0

        return min(1.0, coverage * 0.5 + consistency * 0.5)

    def _find_explanations(
        self,
        entry: KnowledgeEntry,
        all_entries: List[KnowledgeEntry]
    ) -> List[Dict[str, Any]]:
        """Find possible explanations for an entry."""
        explanations = []

        for other in all_entries:
            if other.id == entry.id:
                continue

            if self._could_explain(other, entry):
                explanations.append({
                    "type": "causal",
                    "content": f"{other.name} may explain {entry.name}",
                    "description": f"Causal explanation from {other.name}",
                    "source_id": other.id
                })

        return explanations

    def _evaluate_explanation(
        self,
        explanation: Dict[str, Any],
        entry: KnowledgeEntry,
        all_entries: List[KnowledgeEntry]
    ) -> float:
        """Evaluate quality of an explanation."""
        source_id = explanation.get("source_id")
        if not source_id:
            return 0.0

        source = next((e for e in all_entries if e.id == source_id), None)
        if not source:
            return 0.0

        relevance = self._calculate_similarity(
            source.content, entry.content
        )
        confidence = source.confidence

        return relevance * 0.6 + confidence * 0.4

    def _find_analogies(
        self, entries: List[KnowledgeEntry]
    ) -> List[Tuple[KnowledgeEntry, KnowledgeEntry, float]]:
        """Find analogies between entries."""
        analogies = []

        for i, entry1 in enumerate(entries):
            for entry2 in entries[i + 1:]:
                if entry1.type == entry2.type:
                    similarity = self._calculate_similarity(
                        entry1.content, entry2.content
                    )
                    if 0.3 < similarity < 0.9:
                        analogies.append((entry1, entry2, similarity))

        return analogies

    def _identify_transferable_properties(
        self,
        source: KnowledgeEntry,
        target: KnowledgeEntry
    ) -> List[str]:
        """Identify properties that could be transferred via analogy."""
        properties = []

        if source.metadata.get("category") == target.metadata.get("category"):
            properties.append(f"Category membership: {source.metadata.get('category')}")

        source_words = set(source.content.lower().split())
        target_words = set(target.content.lower().split())
        shared = source_words & target_words

        if shared:
            properties.append(f"Shared concepts: {', '.join(list(shared)[:3])}")

        return properties

    def _find_implications(
        self,
        entry: KnowledgeEntry,
        all_entries: List[KnowledgeEntry],
        current_path: List[str]
    ) -> List[Tuple[str, float]]:
        """Find entries implied by the given entry."""
        implications = []

        for relation in entry.relations:
            if relation.target_id not in current_path:
                implications.append((relation.target_id, relation.weight))

        for other in all_entries:
            if other.id in current_path:
                continue
            if other.id == entry.id:
                continue

            if self._implies(entry, other):
                confidence = self._calculate_similarity(
                    entry.content, other.content
                ) * 0.8
                implications.append((other.id, confidence))

        return implications

    def _find_missing_relations(
        self, entries: List[KnowledgeEntry]
    ) -> List[Tuple[str, str]]:
        """Find potentially missing relations between entries."""
        missing = []

        for entry in entries:
            related_ids = {r.target_id for r in entry.relations}

            for other in entries:
                if other.id == entry.id or other.id in related_ids:
                    continue

                similarity = self._calculate_similarity(
                    entry.content, other.content
                )
                if similarity > 0.6:
                    missing.append((entry.id, "related_to"))

        return missing[:50]

    def _infer_missing_relation(
        self,
        entry_id: str,
        relation_type: str,
        entries: List[KnowledgeEntry]
    ) -> Optional[KnowledgeEntry]:
        """Infer a missing relation."""
        entry = next((e for e in entries if e.id == entry_id), None)
        if not entry:
            return None

        for other in entries:
            if other.id == entry_id:
                continue
            if any(r.target_id == other.id for r in entry.relations):
                continue

            similarity = self._calculate_similarity(
                entry.content, other.content
            )
            if similarity > 0.7:
                return KnowledgeEntry(
                    id=f"inferred_rel_{entry_id}_{other.id}",
                    name=f"Relation: {entry.name} -> {other.name}",
                    type=KnowledgeType.RELATION,
                    content=f"{entry.name} is related to {other.name}",
                    metadata={
                        "inferred": True,
                        "source_entry": entry_id,
                        "target_entry": other.id
                    },
                    relations=[],
                    created_at=datetime.now(),
                    updated_at=datetime.now(),
                    confidence=similarity * 0.8
                )

        return None

    def _apply_completion_rule(
        self,
        rule: InferenceRule,
        entries: List[KnowledgeEntry]
    ) -> List[InferenceResult]:
        """Apply a completion rule to entries."""
        results = []

        for entry in entries:
            if all(p in entry.id for p in rule.premises):
                confidence = entry.confidence * rule.confidence
                if confidence >= self.config.min_confidence:
                    inferred = KnowledgeEntry(
                        id=f"completed_{rule.rule_id}_{entry.id}",
                        name=f"Completed: {entry.name}",
                        type=KnowledgeType.FACT,
                        content=f"{entry.content} (completed via {rule.name})",
                        metadata={"completion_rule": rule.rule_id},
                        relations=[],
                        created_at=datetime.now(),
                        updated_at=datetime.now(),
                        confidence=confidence
                    )
                    results.append(InferenceResult(
                        inferred_entry=inferred,
                        inference_type=InferenceType.DEDUCTIVE,
                        supporting_evidence=[entry.id],
                        confidence=confidence,
                        explanation=f"Applied completion rule: {rule.name}",
                        rule_applied=rule.rule_id
                    ))

        return results

    def _apply_rule(
        self,
        rule: InferenceRule,
        premise_entries: List[KnowledgeEntry]
    ) -> str:
        """Apply a rule to premise entries."""
        premise_contents = [e.content for e in premise_entries]
        return f"By {rule.name}: {' + '.join(premise_contents)} -> {rule.conclusion}"

    def _are_opposite_relations(self, rel1: str, rel2: str) -> bool:
        """Check if two relation types are opposites."""
        opposites = [
            ("greater_than", "less_than"),
            ("parent_of", "child_of"),
            ("causes", "prevents"),
            ("includes", "excludes"),
            ("supports", "opposes")
        ]
        return (rel1, rel2) in opposites or (rel2, rel1) in opposites

    def _conditions_conflict(
        self,
        conditions1: List[Dict],
        conditions2: List[Dict]
    ) -> bool:
        """Check if two sets of conditions conflict."""
        for c1 in conditions1:
            for c2 in conditions2:
                if c1.get("attribute") == c2.get("attribute"):
                    if c1.get("operator") != c2.get("operator"):
                        return True
        return False

    def _could_explain(
        self,
        potential_cause: KnowledgeEntry,
        effect: KnowledgeEntry
    ) -> bool:
        """Check if one entry could explain another."""
        cause_words = set(potential_cause.content.lower().split())
        effect_words = set(effect.content.lower().split())
        overlap = cause_words & effect_words
        return len(overlap) >= 2

    def _implies(
        self,
        premise: KnowledgeEntry,
        conclusion: KnowledgeEntry
    ) -> bool:
        """Check if one entry implies another."""
        premise_words = set(premise.content.lower().split())
        conclusion_words = set(conclusion.content.lower().split())
        if not premise_words or not conclusion_words:
            return False
        overlap = premise_words & conclusion_words
        return len(overlap) / len(conclusion_words) > 0.5

    def _calculate_similarity(self, text1: str, text2: str) -> float:
        """Calculate text similarity."""
        if not text1 or not text2:
            return 0.0
        words1 = set(text1.lower().split())
        words2 = set(text2.lower().split())
        intersection = words1 & words2
        union = words1 | words2
        return len(intersection) / len(union) if union else 0.0

    def get_statistics(self) -> Dict[str, Any]:
        """Get reasoning statistics."""
        return {
            "total_rules": len(self._rules),
            "active_rules": sum(1 for r in self._rules.values() if r.enabled),
            "total_contradictions": len(self._contradiction_log),
            "chains_generated": self._chain_counter,
            "config": {
                "max_chain_length": self.config.max_chain_length,
                "min_confidence": self.config.min_confidence,
                "propagation_method": self.config.propagation_method.value
            }
        }

    def clear_cache(self) -> None:
        """Clear inference cache."""
        self._inference_cache.clear()
        logger.debug("Inference cache cleared")
