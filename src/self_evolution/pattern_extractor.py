"""
Pattern Extraction Module

Identifies patterns from successful interactions, validates them,
and stores them for future reference in the evolution system.
"""

from __future__ import annotations

import hashlib
import logging
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple
import statistics

logger = logging.getLogger(__name__)


class PatternType(Enum):
    """Types of patterns that can be extracted."""
    SUCCESS = "success"
    FAILURE = "failure"
    SEQUENCE = "sequence"
    TEMPORAL = "temporal"
    CONTEXTUAL = "contextual"
    BEHAVIORAL = "behavioral"


class PatternStatus(Enum):
    """Status of a pattern."""
    CANDIDATE = "candidate"
    VALIDATED = "validated"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    REJECTED = "rejected"


@dataclass
class Evidence:
    """Evidence supporting a pattern."""
    event_id: str
    timestamp: datetime
    context: Dict[str, Any]
    outcome: str
    confidence: float = 1.0


@dataclass
class Pattern:
    """Represents an extracted pattern."""
    pattern_id: str
    pattern_type: PatternType
    description: str
    conditions: Dict[str, Any]
    actions: List[str]
    confidence: float
    support: int
    evidence: List[Evidence]
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    status: PatternStatus = PatternStatus.CANDIDATE
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert pattern to dictionary."""
        return {
            "pattern_id": self.pattern_id,
            "pattern_type": self.pattern_type.value,
            "description": self.description,
            "conditions": self.conditions,
            "actions": self.actions,
            "confidence": self.confidence,
            "support": self.support,
            "evidence_count": len(self.evidence),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "status": self.status.value,
            "tags": list(self.tags),
        }


@dataclass
class PatternCluster:
    """A cluster of related patterns."""
    cluster_id: str
    patterns: List[Pattern]
    centroid: Dict[str, Any]
    coherence: float
    created_at: datetime = field(default_factory=datetime.now)


@dataclass
class ValidationResult:
    """Result of pattern validation."""
    pattern_id: str
    is_valid: bool
    confidence_adjustment: float
    reasons: List[str]
    cross_validation_score: Optional[float] = None


class PatternExtractor:
    """
    Extracts patterns from performance data and interactions.
    
    Identifies recurring patterns in successful and failed interactions
    to inform the evolution system about what works and what doesn't.
    """
    
    def __init__(
        self,
        min_confidence: float = 0.6,
        min_support: int = 3,
        window_size: int = 100,
        dedup_threshold: float = 0.9,
    ):
        """
        Initialize the pattern extractor.
        
        Args:
            min_confidence: Minimum confidence for a pattern to be considered
            min_support: Minimum number of occurrences for a pattern
            window_size: Number of recent events to analyze
            dedup_threshold: Similarity threshold for deduplication
        """
        self.min_confidence = min_confidence
        self.min_support = min_support
        self.window_size = window_size
        self.dedup_threshold = dedup_threshold
        
        self._patterns: Dict[str, Pattern] = {}
        self._clusters: Dict[str, PatternCluster] = {}
        self._event_buffer: List[Dict[str, Any]] = []
        self._pattern_counter = 0
        
        logger.info("PatternExtractor initialized")
    
    def add_event(self, event: Dict[str, Any]) -> None:
        """
        Add an event to the buffer for pattern analysis.
        
        Args:
            event: Event data dictionary
        """
        self._event_buffer.append(event)
        if len(self._event_buffer) > self.window_size:
            self._event_buffer.pop(0)
    
    def extract_patterns(
        self,
        events: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Pattern]:
        """
        Extract patterns from events.
        
        Args:
            events: Optional list of events (uses buffer if None)
            
        Returns:
            List of extracted patterns
        """
        data = events or self._event_buffer
        if len(data) < self.min_support:
            logger.debug("Insufficient data for pattern extraction")
            return []
        
        patterns: List[Pattern] = []
        
        success_patterns = self._extract_success_patterns(data)
        patterns.extend(success_patterns)
        
        failure_patterns = self._extract_failure_patterns(data)
        patterns.extend(failure_patterns)
        
        sequence_patterns = self._extract_sequence_patterns(data)
        patterns.extend(sequence_patterns)
        
        contextual_patterns = self._extract_contextual_patterns(data)
        patterns.extend(contextual_patterns)
        
        deduplicated = self._deduplicate_patterns(patterns)
        
        validated = []
        for pattern in deduplicated:
            result = self.validate_pattern(pattern)
            if result.is_valid:
                pattern.status = PatternStatus.VALIDATED
                validated.append(pattern)
                self._store_pattern(pattern)
        
        logger.info(f"Extracted {len(validated)} validated patterns")
        return validated
    
    def _extract_success_patterns(
        self, events: List[Dict[str, Any]]
    ) -> List[Pattern]:
        """Extract patterns from successful events."""
        patterns = []
        
        successes = [e for e in events if e.get("success", False)]
        if len(successes) < self.min_support:
            return patterns
        
        action_counter: Dict[str, int] = Counter()
        context_features: Dict[str, Counter] = defaultdict(Counter)
        
        for event in successes:
            actions = event.get("actions", [])
            for action in actions:
                action_counter[action] += 1
            
            context = event.get("context", {})
            for key, value in context.items():
                context_features[key][str(value)] += 1
        
        common_actions = [
            action for action, count in action_counter.items()
            if count >= self.min_support
        ]
        
        if common_actions:
            conditions = {}
            for key, counter in context_features.items():
                most_common = counter.most_common(1)
                if most_common and most_common[0][1] >= self.min_support:
                    conditions[key] = most_common[0][0]
            
            confidence = min(1.0, len(successes) / len(events))
            
            pattern = self._create_pattern(
                pattern_type=PatternType.SUCCESS,
                description=f"Success pattern with actions: {common_actions}",
                conditions=conditions,
                actions=common_actions,
                confidence=confidence,
                support=len(successes),
                evidence=self._create_evidence_list(successes[:10]),
                tags={"success", "auto_extracted"},
            )
            patterns.append(pattern)
        
        return patterns
    
    def _extract_failure_patterns(
        self, events: List[Dict[str, Any]]
    ) -> List[Pattern]:
        """Extract patterns from failed events."""
        patterns = []
        
        failures = [e for e in events if not e.get("success", True)]
        if len(failures) < self.min_support:
            return patterns
        
        error_types: Counter = Counter()
        failure_contexts: Dict[str, Counter] = defaultdict(Counter)
        
        for event in failures:
            error_type = event.get("error_type", "unknown")
            error_types[error_type] += 1
            
            context = event.get("context", {})
            for key, value in context.items():
                failure_contexts[key][str(value)] += 1
        
        for error_type, count in error_types.most_common(3):
            if count >= self.min_support:
                conditions = {"error_type": error_type}
                
                for key, counter in failure_contexts.items():
                    most_common = counter.most_common(1)
                    if most_common and most_common[0][1] >= self.min_support:
                        conditions[key] = most_common[0][0]
                
                confidence = count / len(failures)
                
                pattern = self._create_pattern(
                    pattern_type=PatternType.FAILURE,
                    description=f"Failure pattern: {error_type}",
                    conditions=conditions,
                    actions=[f"avoid_{error_type}"],
                    confidence=confidence,
                    support=count,
                    evidence=self._create_evidence_list(failures[:10]),
                    tags={"failure", "error", error_type},
                )
                patterns.append(pattern)
        
        return patterns
    
    def _extract_sequence_patterns(
        self, events: List[Dict[str, Any]]
    ) -> List[Pattern]:
        """Extract sequential action patterns."""
        patterns = []
        
        sequences: List[Tuple[str, ...]] = []
        for event in events:
            actions = event.get("actions", [])
            if len(actions) >= 2:
                for i in range(len(actions) - 1):
                    seq = (actions[i], actions[i + 1])
                    sequences.append(seq)
        
        seq_counter: Counter = Counter(sequences)
        
        for seq, count in seq_counter.most_common(5):
            if count >= self.min_support:
                confidence = count / len(sequences) if sequences else 0
                
                pattern = self._create_pattern(
                    pattern_type=PatternType.SEQUENCE,
                    description=f"Sequence: {seq[0]} -> {seq[1]}",
                    conditions={"sequence": list(seq)},
                    actions=list(seq),
                    confidence=confidence,
                    support=count,
                    evidence=[],
                    tags={"sequence", "auto_extracted"},
                )
                patterns.append(pattern)
        
        return patterns
    
    def _extract_contextual_patterns(
        self, events: List[Dict[str, Any]]
    ) -> List[Pattern]:
        """Extract patterns based on context conditions."""
        patterns = []
        
        context_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        
        for event in events:
            context = event.get("context", {})
            task_type = context.get("task_type", "unknown")
            context_groups[task_type].append(event)
        
        for task_type, group_events in context_groups.items():
            if len(group_events) < self.min_support:
                continue
            
            successes = [e for e in group_events if e.get("success", False)]
            if len(successes) < self.min_support:
                continue
            
            success_rate = len(successes) / len(group_events)
            
            if success_rate > 0.7:
                common_actions = Counter()
                for event in successes:
                    for action in event.get("actions", []):
                        common_actions[action] += 1
                
                top_actions = [
                    action for action, _ in common_actions.most_common(3)
                ]
                
                pattern = self._create_pattern(
                    pattern_type=PatternType.CONTEXTUAL,
                    description=f"Context pattern for {task_type}",
                    conditions={"task_type": task_type},
                    actions=top_actions,
                    confidence=success_rate,
                    support=len(successes),
                    evidence=self._create_evidence_list(successes[:5]),
                    tags={"contextual", task_type},
                )
                patterns.append(pattern)
        
        return patterns
    
    def _create_pattern(
        self,
        pattern_type: PatternType,
        description: str,
        conditions: Dict[str, Any],
        actions: List[str],
        confidence: float,
        support: int,
        evidence: List[Evidence],
        tags: Set[str],
    ) -> Pattern:
        """Create a new pattern with a generated ID."""
        self._pattern_counter += 1
        pattern_id = f"pat_{pattern_type.value}_{self._pattern_counter:06d}"
        
        return Pattern(
            pattern_id=pattern_id,
            pattern_type=pattern_type,
            description=description,
            conditions=conditions,
            actions=actions,
            confidence=confidence,
            support=support,
            evidence=evidence,
            tags=tags,
        )
    
    def _create_evidence_list(
        self, events: List[Dict[str, Any]]
    ) -> List[Evidence]:
        """Create evidence list from events."""
        evidence_list = []
        for i, event in enumerate(events[:10]):
            evidence_list.append(Evidence(
                event_id=f"evt_{i}",
                timestamp=datetime.now(),
                context=event.get("context", {}),
                outcome="success" if event.get("success") else "failure",
            ))
        return evidence_list
    
    def validate_pattern(self, pattern: Pattern) -> ValidationResult:
        """
        Validate a pattern against criteria.
        
        Args:
            pattern: The pattern to validate
            
        Returns:
            ValidationResult with validation outcome
        """
        reasons = []
        confidence_adj = 0.0
        
        if pattern.confidence < self.min_confidence:
            reasons.append(
                f"Confidence {pattern.confidence:.2f} below threshold {self.min_confidence}"
            )
            return ValidationResult(
                pattern_id=pattern.pattern_id,
                is_valid=False,
                confidence_adjustment=0.0,
                reasons=reasons,
            )
        
        if pattern.support < self.min_support:
            reasons.append(
                f"Support {pattern.support} below minimum {self.min_support}"
            )
            return ValidationResult(
                pattern_id=pattern.pattern_id,
                is_valid=False,
                confidence_adjustment=0.0,
                reasons=reasons,
            )
        
        if len(pattern.actions) == 0:
            reasons.append("No actions defined")
            return ValidationResult(
                pattern_id=pattern.pattern_id,
                is_valid=False,
                confidence_adjustment=0.0,
                reasons=reasons,
            )
        
        if pattern.pattern_type == PatternType.SUCCESS:
            if pattern.confidence > 0.9:
                confidence_adj = 0.05
                reasons.append("High confidence success pattern")
        
        elif pattern.pattern_type == PatternType.FAILURE:
            if pattern.support > 5:
                confidence_adj = 0.03
                reasons.append("Well-supported failure pattern")
        
        cross_val_score = self._cross_validate(pattern)
        
        if cross_val_score < 0.5:
            reasons.append(f"Low cross-validation score: {cross_val_score:.2f}")
            confidence_adj -= 0.1
        
        is_valid = True
        reasons.append("Pattern passes all validation checks")
        
        return ValidationResult(
            pattern_id=pattern.pattern_id,
            is_valid=is_valid,
            confidence_adjustment=confidence_adj,
            reasons=reasons,
            cross_validation_score=cross_val_score,
        )
    
    def _cross_validate(self, pattern: Pattern) -> float:
        """Perform cross-validation on a pattern."""
        if len(pattern.evidence) < 2:
            return 0.5
        
        split_idx = len(pattern.evidence) // 2
        half1 = pattern.evidence[:split_idx]
        half2 = pattern.evidence[split_idx:]
        
        score1 = sum(e.confidence for e in half1) / len(half1)
        score2 = sum(e.confidence for e in half2) / len(half2)
        
        agreement = 1.0 - abs(score1 - score2)
        return agreement
    
    def _deduplicate_patterns(
        self, patterns: List[Pattern]
    ) -> List[Pattern]:
        """Remove duplicate patterns."""
        if not patterns:
            return []
        
        unique_patterns: List[Pattern] = []
        seen_hashes: Set[str] = set()
        
        for pattern in patterns:
            pattern_hash = self._compute_pattern_hash(pattern)
            
            if pattern_hash not in seen_hashes:
                seen_hashes.add(pattern_hash)
                unique_patterns.append(pattern)
            else:
                logger.debug(f"Deduplicated pattern {pattern.pattern_id}")
        
        return unique_patterns
    
    def _compute_pattern_hash(self, pattern: Pattern) -> str:
        """Compute a hash for deduplication."""
        content = f"{pattern.pattern_type.value}:{sorted(pattern.actions)}:{sorted(pattern.conditions.keys())}"
        return hashlib.md5(content.encode()).hexdigest()
    
    def _store_pattern(self, pattern: Pattern) -> None:
        """Store a validated pattern."""
        self._patterns[pattern.pattern_id] = pattern
        logger.debug(f"Stored pattern {pattern.pattern_id}")
    
    def get_pattern(self, pattern_id: str) -> Optional[Pattern]:
        """Retrieve a pattern by ID."""
        return self._patterns.get(pattern_id)
    
    def get_patterns_by_type(
        self, pattern_type: PatternType
    ) -> List[Pattern]:
        """Get all patterns of a specific type."""
        return [
            p for p in self._patterns.values()
            if p.pattern_type == pattern_type
        ]
    
    def get_active_patterns(self) -> List[Pattern]:
        """Get all active patterns."""
        return [
            p for p in self._patterns.values()
            if p.status == PatternStatus.ACTIVE
        ]
    
    def cluster_patterns(
        self, patterns: Optional[List[Pattern]] = None
    ) -> List[PatternCluster]:
        """
        Cluster similar patterns together.
        
        Args:
            patterns: Patterns to cluster (uses stored if None)
            
        Returns:
            List of pattern clusters
        """
        data = patterns or list(self._patterns.values())
        if len(data) < 2:
            return []
        
        clusters: List[PatternCluster] = []
        assigned: Set[str] = set()
        
        for i, pattern_a in enumerate(data):
            if pattern_a.pattern_id in assigned:
                continue
            
            cluster_patterns = [pattern_a]
            assigned.add(pattern_a.pattern_id)
            
            for j, pattern_b in enumerate(data):
                if i == j or pattern_b.pattern_id in assigned:
                    continue
                
                similarity = self._compute_similarity(pattern_a, pattern_b)
                if similarity >= self.dedup_threshold:
                    cluster_patterns.append(pattern_b)
                    assigned.add(pattern_b.pattern_id)
            
            if len(cluster_patterns) > 1:
                cluster_id = f"cluster_{len(clusters) + 1:04d}"
                centroid = self._compute_centroid(cluster_patterns)
                coherence = self._compute_coherence(cluster_patterns)
                
                cluster = PatternCluster(
                    cluster_id=cluster_id,
                    patterns=cluster_patterns,
                    centroid=centroid,
                    coherence=coherence,
                )
                clusters.append(cluster)
                self._clusters[cluster_id] = cluster
        
        logger.info(f"Created {len(clusters)} clusters")
        return clusters
    
    def _compute_similarity(
        self, pattern_a: Pattern, pattern_b: Pattern
    ) -> float:
        """Compute similarity between two patterns."""
        if pattern_a.pattern_type != pattern_b.pattern_type:
            return 0.0
        
        actions_a = set(pattern_a.actions)
        actions_b = set(pattern_b.actions)
        
        if not actions_a and not actions_b:
            return 1.0
        
        intersection = len(actions_a & actions_b)
        union = len(actions_a | actions_b)
        
        if union == 0:
            return 0.0
        
        jaccard = intersection / union
        
        keys_a = set(pattern_a.conditions.keys())
        keys_b = set(pattern_b.conditions.keys())
        key_overlap = len(keys_a & keys_b) / max(len(keys_a | keys_b), 1)
        
        return 0.7 * jaccard + 0.3 * key_overlap
    
    def _compute_centroid(
        self, patterns: List[Pattern]
    ) -> Dict[str, Any]:
        """Compute centroid of a pattern cluster."""
        all_actions: Counter = Counter()
        all_conditions: Dict[str, Counter] = defaultdict(Counter)
        
        for pattern in patterns:
            for action in pattern.actions:
                all_actions[action] += 1
            for key, value in pattern.conditions.items():
                all_conditions[key][str(value)] += 1
        
        centroid = {
            "common_actions": [
                action for action, _ in all_actions.most_common(3)
            ],
            "common_conditions": {
                key: counter.most_common(1)[0][0]
                for key, counter in all_conditions.items()
            },
            "avg_confidence": statistics.mean(
                p.confidence for p in patterns
            ),
        }
        
        return centroid
    
    def _compute_coherence(self, patterns: List[Pattern]) -> float:
        """Compute coherence score for a cluster."""
        if len(patterns) < 2:
            return 1.0
        
        similarities = []
        for i in range(len(patterns)):
            for j in range(i + 1, len(patterns)):
                sim = self._compute_similarity(patterns[i], patterns[j])
                similarities.append(sim)
        
        return statistics.mean(similarities) if similarities else 0.0
    
    def get_statistics(self) -> Dict[str, Any]:
        """Get extraction statistics."""
        type_counts = Counter(
            p.pattern_type.value for p in self._patterns.values()
        )
        status_counts = Counter(
            p.status.value for p in self._patterns.values()
        )
        
        return {
            "total_patterns": len(self._patterns),
            "by_type": dict(type_counts),
            "by_status": dict(status_counts),
            "total_clusters": len(self._clusters),
            "buffer_size": len(self._event_buffer),
        }
    
    def export_patterns(self) -> List[Dict[str, Any]]:
        """Export all patterns as dictionaries."""
        return [p.to_dict() for p in self._patterns.values()]
    
    def clear_buffer(self) -> None:
        """Clear the event buffer."""
        self._event_buffer.clear()
        logger.debug("Event buffer cleared")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    
    extractor = PatternExtractor(
        min_confidence=0.5,
        min_support=2,
        window_size=50,
    )
    
    test_events = [
        {
            "success": True,
            "actions": ["search", "analyze", "respond"],
            "context": {"task_type": "research", "complexity": "high"},
        }
        for _ in range(10)
    ] + [
        {
            "success": False,
            "actions": ["search", "fail"],
            "error_type": "timeout",
            "context": {"task_type": "research", "complexity": "high"},
        }
        for _ in range(5)
    ]
    
    for event in test_events:
        extractor.add_event(event)
    
    patterns = extractor.extract_patterns()
    print(f"Extracted {len(patterns)} patterns")
    
    for pattern in patterns:
        print(f"  - {pattern.description} (confidence: {pattern.confidence:.2f})")
    
    clusters = extractor.cluster_patterns()
    print(f"\nCreated {len(clusters)} clusters")
    
    print(f"\nStatistics: {extractor.get_statistics()}")
