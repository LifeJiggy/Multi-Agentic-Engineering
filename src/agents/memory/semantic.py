"""Semantic memory implementation for the Multi-Agent Engineering System.

Provides long-term structured knowledge storage with concepts, relations,
and facts that agents can query and update across sessions.
"""

from __future__ import annotations

import json
import logging
import time
import threading
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    Iterator,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


class ConceptType(Enum):
    """Types of concepts in semantic memory."""

    ENTITY = auto()
    ACTION = auto()
    ATTRIBUTE = auto()
    RELATION = auto()
    PROCEDURE = auto()
    RULE = auto()
    FACT = auto()
    CATEGORY = auto()


class RelationType(Enum):
    """Types of relations between concepts."""

    IS_A = auto()
    HAS = auto()
    PART_OF = auto()
    CAUSES = auto()
    ENABLES = auto()
    CONTRADICTS = auto()
    SIMILAR_TO = auto()
    OPPOSITE_OF = auto()
    USED_FOR = auto()
    CREATED_BY = auto()
    CUSTOM = auto()


@dataclass
class Concept:
    """A concept in semantic memory."""

    concept_id: str
    name: str
    concept_type: ConceptType
    description: str = ""
    attributes: Dict[str, Any] = field(default_factory=dict)
    embedding: Optional[List[float]] = None
    confidence: float = 1.0
    source: str = ""
    created_at: float = field(default_factory=time.time)
    last_accessed: float = field(default_factory=time.time)
    access_count: int = 0
    tags: Set[str] = field(default_factory=set)

    @property
    def age_days(self) -> float:
        return (time.time() - self.created_at) / 86400

    def access(self) -> None:
        self.last_accessed = time.time()
        self.access_count += 1

    def merge(self, other: Concept) -> None:
        self.attributes.update(other.attributes)
        self.tags.update(other.tags)
        if other.confidence > self.confidence:
            self.confidence = other.confidence
            self.description = other.description

    def to_dict(self) -> Dict[str, Any]:
        return {
            "concept_id": self.concept_id,
            "name": self.name,
            "type": self.concept_type.name,
            "description": self.description[:200],
            "confidence": round(self.confidence, 3),
            "attributes": len(self.attributes),
            "tags": list(self.tags),
        }


@dataclass
class Relation:
    """A relation between two concepts."""

    relation_id: str
    source_id: str
    target_id: str
    relation_type: RelationType
    weight: float = 1.0
    confidence: float = 1.0
    evidence: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)

    @property
    def is_bidirectional(self) -> bool:
        return self.relation_type in {
            RelationType.SIMILAR_TO,
            RelationType.CONTRADICTS,
            RelationType.OPPOSITE_OF,
        }

    def to_dict(self) -> Dict[str, Any]:
        return {
            "relation_id": self.relation_id,
            "source": self.source_id,
            "target": self.target_id,
            "type": self.relation_type.name,
            "weight": round(self.weight, 3),
            "confidence": round(self.confidence, 3),
        }


@dataclass
class Fact:
    """A factual statement in semantic memory."""

    fact_id: str
    statement: str
    subject_id: Optional[str] = None
    predicate: str = ""
    object_value: str = ""
    confidence: float = 1.0
    source: str = ""
    evidence: List[str] = field(default_factory=list)
    contradictions: List[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    last_verified: Optional[float] = None
    tags: Set[str] = field(default_factory=set)

    @property
    def net_confidence(self) -> float:
        penalty = len(self.contradictions) * 0.2
        return max(0.0, min(1.0, self.confidence - penalty))

    @property
    def is_verified(self) -> bool:
        if self.last_verified is None:
            return False
        return (time.time() - self.last_verified) < 86400 * 30

    def verify(self) -> None:
        self.last_verified = time.time()

    def contradict(self, other_fact_id: str) -> None:
        if other_fact_id not in self.contradictions:
            self.contradictions.append(other_fact_id)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fact_id": self.fact_id,
            "statement": self.statement[:200],
            "confidence": round(self.net_confidence, 3),
            "source": self.source,
            "verified": self.is_verified,
        }


@dataclass
class KnowledgeGraph:
    """A knowledge graph of concepts and relations."""

    concepts: Dict[str, Concept] = field(default_factory=dict)
    relations: Dict[str, Relation] = field(default_factory=dict)
    facts: Dict[str, Fact] = field(default_factory=dict)

    @property
    def concept_count(self) -> int:
        return len(self.concepts)

    @property
    def relation_count(self) -> int:
        return len(self.relations)

    @property
    def fact_count(self) -> int:
        return len(self.facts)

    def get_neighbors(
        self, concept_id: str, relation_type: Optional[RelationType] = None
    ) -> List[Tuple[Concept, Relation]]:
        neighbors = []
        for rel in self.relations.values():
            if rel.source_id == concept_id:
                if relation_type is None or rel.relation_type == relation_type:
                    target = self.concepts.get(rel.target_id)
                    if target:
                        neighbors.append((target, rel))
            elif rel.is_bidirectional and rel.target_id == concept_id:
                if relation_type is None or rel.relation_type == relation_type:
                    source = self.concepts.get(rel.source_id)
                    if source:
                        neighbors.append((source, rel))
        return neighbors

    def find_path(
        self, start_id: str, end_id: str, max_depth: int = 5
    ) -> Optional[List[Tuple[Concept, Relation]]]:
        if start_id == end_id:
            return []

        visited: Set[str] = set()
        queue: List[Tuple[str, List[Tuple[Concept, Relation]]]] = [(start_id, [])]

        for _ in range(max_depth):
            next_queue: List[Tuple[str, List[Tuple[Concept, Relation]]]] = []
            for current_id, path in queue:
                if current_id in visited:
                    continue
                visited.add(current_id)

                neighbors = self.get_neighbors(current_id)
                for neighbor, rel in neighbors:
                    new_path = path + [(neighbor, rel)]
                    if neighbor.concept_id == end_id:
                        return new_path
                    next_queue.append((neighbor.concept_id, new_path))

            queue = next_queue
            if not queue:
                break

        return None

    def subgraph(
        self,
        center_id: str,
        max_hops: int = 2,
    ) -> KnowledgeGraph:
        graph = KnowledgeGraph()
        visited: Set[str] = set()
        queue = [(center_id, 0)]

        while queue:
            current_id, depth = queue.pop(0)
            if current_id in visited or depth > max_hops:
                continue
            visited.add(current_id)

            concept = self.concepts.get(current_id)
            if concept:
                graph.concepts[current_id] = concept

            neighbors = self.get_neighbors(current_id)
            for neighbor, rel in neighbors:
                graph.relations[rel.relation_id] = rel
                if neighbor.concept_id not in visited:
                    queue.append((neighbor.concept_id, depth + 1))

        return graph

    def to_dict(self) -> Dict[str, Any]:
        return {
            "concepts": self.concept_count,
            "relations": self.relation_count,
            "facts": self.fact_count,
        }


class ConceptExtractor:
    """Extracts concepts from text."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def extract(self, text: str) -> List[Concept]:
        if self._llm_fn:
            return self._llm_extract(text)
        return self._heuristic_extract(text)

    def _heuristic_extract(self, text: str) -> List[Concept]:
        concepts = []
        words = text.split()
        significant = [w for w in words if len(w) > 4 and w[0].isupper()]

        seen = set()
        for word in significant[:10]:
            if word.lower() in seen:
                continue
            seen.add(word.lower())
            concepts.append(Concept(
                concept_id=str(uuid.uuid4())[:8],
                name=word,
                concept_type=ConceptType.ENTITY,
                description=f"Entity: {word}",
            ))
        return concepts

    def _llm_extract(self, text: str) -> List[Concept]:
        prompt = (
            f"Extract key concepts from this text:\n\n{text[:3000]}\n\n"
            'Respond with JSON array:\n'
            '[{"name": "<concept>", "type": "<ENTITY|ACTION|ATTRIBUTE|PROCEDURE|FACT>",'
            ' "description": "<brief>", "attributes": {"<key>": "<value>"}}]'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            concepts = []
            for item in parsed if isinstance(parsed, list) else []:
                try:
                    ctype = ConceptType[item.get("type", "ENTITY").upper()]
                except KeyError:
                    ctype = ConceptType.ENTITY
                concepts.append(Concept(
                    concept_id=str(uuid.uuid4())[:8],
                    name=item.get("name", ""),
                    concept_type=ctype,
                    description=item.get("description", ""),
                    attributes=item.get("attributes", {}),
                ))
            return concepts
        except Exception as exc:
            logger.warning("LLM extraction failed: %s", exc)
            return self._heuristic_extract(text)


class RelationExtractor:
    """Extracts relations between concepts."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def extract(
        self, text: str, concepts: List[Concept]
    ) -> List[Relation]:
        if self._llm_fn:
            return self._llm_extract(text, concepts)
        return self._heuristic_extract(concepts)

    def _heuristic_extract(self, concepts: List[Concept]) -> List[Relation]:
        relations = []
        for i in range(len(concepts)):
            for j in range(i + 1, min(i + 3, len(concepts))):
                relations.append(Relation(
                    relation_id=str(uuid.uuid4())[:8],
                    source_id=concepts[i].concept_id,
                    target_id=concepts[j].concept_id,
                    relation_type=RelationType.SIMILAR_TO,
                    weight=0.5,
                ))
        return relations

    def _llm_extract(self, text: str, concepts: List[Concept]) -> List[Relation]:
        concept_names = {c.concept_id: c.name for c in concepts}
        prompt = (
            f"Extract relations between these concepts from the text:\n"
            f"Concepts: {list(concept_names.values())[:20]}\n\n"
            f"Text: {text[:2000]}\n\n"
            'Respond with JSON array:\n'
            '[{"source": "<name>", "target": "<name>",'
            ' "type": "<IS_A|HAS|PART_OF|CAUSES|ENABLES|USED_FOR>",'
            ' "weight": <0.0-1.0>}]'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            name_to_id = {c.name.lower(): c.concept_id for c in concepts}
            relations = []
            for item in parsed if isinstance(parsed, list) else []:
                src_name = item.get("source", "").lower()
                tgt_name = item.get("target", "").lower()
                src_id = name_to_id.get(src_name)
                tgt_id = name_to_id.get(tgt_name)
                if src_id and tgt_id:
                    try:
                        rtype = RelationType[item.get("type", "SIMILAR_TO").upper()]
                    except KeyError:
                        rtype = RelationType.SIMILAR_TO
                    relations.append(Relation(
                        relation_id=str(uuid.uuid4())[:8],
                        source_id=src_id,
                        target_id=tgt_id,
                        relation_type=rtype,
                        weight=float(item.get("weight", 0.5)),
                    ))
            return relations
        except Exception as exc:
            logger.warning("LLM relation extraction failed: %s", exc)
            return self._heuristic_extract(concepts)


class SemanticMemory:
    """Long-term semantic memory with knowledge graph.

    Stores concepts, relations, and facts as a queryable knowledge graph.
    Supports concept extraction, relation discovery, and graph traversal.
    """

    def __init__(
        self,
        max_concepts: int = 10000,
        agent_id: str = "",
        llm_fn: Optional[Callable[[str], str]] = None,
    ) -> None:
        self._agent_id = agent_id
        self._max_concepts = max_concepts
        self._graph = KnowledgeGraph()
        self._lock = threading.RLock()

        self._concept_extractor = ConceptExtractor(llm_fn=llm_fn)
        self._relation_extractor = RelationExtractor(llm_fn=llm_fn)
        self._llm_fn = llm_fn

    @property
    def graph(self) -> KnowledgeGraph:
        return self._graph

    @property
    def concept_count(self) -> int:
        return self._graph.concept_count

    @property
    def relation_count(self) -> int:
        return self._graph.relation_count

    @property
    def fact_count(self) -> int:
        return self._graph.fact_count

    def add_concept(
        self,
        name: str,
        concept_type: ConceptType = ConceptType.ENTITY,
        description: str = "",
        attributes: Optional[Dict[str, Any]] = None,
        tags: Optional[Set[str]] = None,
        confidence: float = 1.0,
        source: str = "",
    ) -> Concept:
        with self._lock:
            existing = self._find_concept_by_name(name)
            if existing:
                existing.access()
                if description:
                    existing.description = description
                if attributes:
                    existing.attributes.update(attributes)
                if confidence > existing.confidence:
                    existing.confidence = confidence
                return existing

            if len(self._graph.concepts) >= self._max_concepts:
                self._evict_concepts()

            concept = Concept(
                concept_id=str(uuid.uuid4())[:8],
                name=name,
                concept_type=concept_type,
                description=description,
                attributes=attributes or {},
                confidence=confidence,
                source=source,
                tags=tags or set(),
            )
            self._graph.concepts[concept.concept_id] = concept
            return concept

    def add_relation(
        self,
        source_id: str,
        target_id: str,
        relation_type: RelationType = RelationType.SIMILAR_TO,
        weight: float = 1.0,
        confidence: float = 1.0,
        evidence: Optional[List[str]] = None,
    ) -> Optional[Relation]:
        with self._lock:
            if source_id not in self._graph.concepts or target_id not in self._graph.concepts:
                return None

            relation = Relation(
                relation_id=str(uuid.uuid4())[:8],
                source_id=source_id,
                target_id=target_id,
                relation_type=relation_type,
                weight=weight,
                confidence=confidence,
                evidence=evidence or [],
            )
            self._graph.relations[relation.relation_id] = relation
            return relation

    def add_fact(
        self,
        statement: str,
        subject_id: Optional[str] = None,
        predicate: str = "",
        object_value: str = "",
        confidence: float = 1.0,
        source: str = "",
        evidence: Optional[List[str]] = None,
    ) -> Fact:
        with self._lock:
            fact = Fact(
                fact_id=str(uuid.uuid4())[:8],
                statement=statement,
                subject_id=subject_id,
                predicate=predicate,
                object_value=object_value,
                confidence=confidence,
                source=source,
                evidence=evidence or [],
            )
            self._graph.facts[fact.fact_id] = fact
            return fact

    def ingest_text(self, text: str) -> Dict[str, int]:
        concepts = self._concept_extractor.extract(text)
        added_concepts = 0
        for concept in concepts:
            existing = self._find_concept_by_name(concept.name)
            if not existing:
                self._graph.concepts[concept.concept_id] = concept
                added_concepts += 1
            else:
                existing.merge(concept)

        relations = self._relation_extractor.extract(text, concepts)
        added_relations = 0
        for rel in relations:
            if rel.source_id in self._graph.concepts and rel.target_id in self._graph.concepts:
                self._graph.relations[rel.relation_id] = rel
                added_relations += 1

        return {"concepts_added": added_concepts, "relations_added": added_relations}

    def query_concepts(
        self,
        name: Optional[str] = None,
        concept_type: Optional[ConceptType] = None,
        tags: Optional[Set[str]] = None,
        min_confidence: float = 0.0,
        max_results: int = 50,
    ) -> List[Concept]:
        with self._lock:
            results = list(self._graph.concepts.values())

        if name:
            name_lower = name.lower()
            results = [c for c in results if name_lower in c.name.lower()]

        if concept_type:
            results = [c for c in results if c.concept_type == concept_type]

        if tags:
            results = [c for c in results if tags & c.tags]

        results = [c for c in results if c.confidence >= min_confidence]
        results.sort(key=lambda c: (c.confidence, c.access_count), reverse=True)
        return results[:max_results]

    def query_facts(
        self,
        subject: Optional[str] = None,
        predicate: Optional[str] = None,
        min_confidence: float = 0.0,
        max_results: int = 50,
    ) -> List[Fact]:
        with self._lock:
            results = list(self._graph.facts.values())

        if subject:
            subject_lower = subject.lower()
            results = [f for f in results if subject_lower in f.statement.lower()]

        if predicate:
            pred_lower = predicate.lower()
            results = [f for f in results if pred_lower in f.predicate.lower()]

        results = [f for f in results if f.net_confidence >= min_confidence]
        results.sort(key=lambda f: f.net_confidence, reverse=True)
        return results[:max_results]

    def get_concept(self, concept_id: str) -> Optional[Concept]:
        concept = self._graph.concepts.get(concept_id)
        if concept:
            concept.access()
        return concept

    def get_neighbors(
        self,
        concept_id: str,
        relation_type: Optional[RelationType] = None,
        max_hops: int = 1,
    ) -> List[Tuple[Concept, Relation]]:
        return self._graph.get_neighbors(concept_id, relation_type)

    def find_path(
        self, start_id: str, end_id: str, max_depth: int = 5
    ) -> Optional[List[Tuple[Concept, Relation]]]:
        return self._graph.find_path(start_id, end_id, max_depth)

    def get_subgraph(self, center_id: str, max_hops: int = 2) -> KnowledgeGraph:
        return self._graph.subgraph(center_id, max_hops)

    def update_concept(
        self, concept_id: str, updates: Dict[str, Any]
    ) -> bool:
        concept = self._graph.concepts.get(concept_id)
        if concept is None:
            return False
        if "description" in updates:
            concept.description = updates["description"]
        if "attributes" in updates:
            concept.attributes.update(updates["attributes"])
        if "confidence" in updates:
            concept.confidence = updates["confidence"]
        if "tags" in updates:
            concept.tags.update(updates["tags"])
        return True

    def remove_concept(self, concept_id: str) -> bool:
        with self._lock:
            if concept_id not in self._graph.concepts:
                return False
            del self._graph.concepts[concept_id]
            to_remove = [
                rid for rid, rel in self._graph.relations.items()
                if rel.source_id == concept_id or rel.target_id == concept_id
            ]
            for rid in to_remove:
                del self._graph.relations[rid]
            return True

    def _find_concept_by_name(self, name: str) -> Optional[Concept]:
        name_lower = name.lower()
        for concept in self._graph.concepts.values():
            if concept.name.lower() == name_lower:
                return concept
        return None

    def _evict_concepts(self) -> None:
        sorted_concepts = sorted(
            self._graph.concepts.values(),
            key=lambda c: (c.confidence, c.access_count),
        )
        to_remove = max(1, len(sorted_concepts) // 10)
        for concept in sorted_concepts[:to_remove]:
            self.remove_concept(concept.concept_id)

    def stats(self) -> Dict[str, Any]:
        type_counts: Dict[str, int] = defaultdict(int)
        for concept in self._graph.concepts.values():
            type_counts[concept.concept_type.name] += 1

        rel_counts: Dict[str, int] = defaultdict(int)
        for rel in self._graph.relations.values():
            rel_counts[rel.relation_type.name] += 1

        return {
            "agent_id": self._agent_id,
            "concepts": self._graph.concept_count,
            "relations": self._graph.relation_count,
            "facts": self._graph.fact_count,
            "concept_types": dict(type_counts),
            "relation_types": dict(rel_counts),
            "max_concepts": self._max_concepts,
            "utilization": round(
                self._graph.concept_count / max(1, self._max_concepts), 3
            ),
        }

    def export_graph(self) -> Dict[str, Any]:
        return {
            "concepts": {
                cid: c.to_dict() for cid, c in self._graph.concepts.items()
            },
            "relations": {
                rid: r.to_dict() for rid, r in self._graph.relations.items()
            },
            "facts": {
                fid: f.to_dict() for fid, f in self._graph.facts.items()
            },
        }

    def import_graph(self, data: Dict[str, Any]) -> Dict[str, int]:
        imported = {"concepts": 0, "relations": 0, "facts": 0}
        for cid, cdata in data.get("concepts", {}).items():
            concept = Concept(
                concept_id=cid,
                name=cdata.get("name", ""),
                concept_type=ConceptType[cdata.get("type", "ENTITY")],
                description=cdata.get("description", ""),
                confidence=cdata.get("confidence", 1.0),
            )
            self._graph.concepts[cid] = concept
            imported["concepts"] += 1

        for rid, rdata in data.get("relations", {}).items():
            if rdata.get("source") in self._graph.concepts and rdata.get("target") in self._graph.concepts:
                relation = Relation(
                    relation_id=rid,
                    source_id=rdata.get("source", ""),
                    target_id=rdata.get("target", ""),
                    relation_type=RelationType[rdata.get("type", "SIMILAR_TO")],
                    weight=rdata.get("weight", 1.0),
                    confidence=rdata.get("confidence", 1.0),
                )
                self._graph.relations[rid] = relation
                imported["relations"] += 1

        for fid, fdata in data.get("facts", {}).items():
            fact = Fact(
                fact_id=fid,
                statement=fdata.get("statement", ""),
                confidence=fdata.get("confidence", 1.0),
                source=fdata.get("source", ""),
            )
            self._graph.facts[fid] = fact
            imported["facts"] += 1

        return imported

    def clear(self) -> None:
        with self._lock:
            self._graph = KnowledgeGraph()

    def __len__(self) -> int:
        return self._graph.concept_count

    def __contains__(self, concept_name: str) -> bool:
        return self._find_concept_by_name(concept_name) is not None

    def __repr__(self) -> str:
        return (
            f"SemanticMemory(agent={self._agent_id!r}, "
            f"concepts={self._graph.concept_count}, "
            f"relations={self._graph.relation_count}, "
            f"facts={self._graph.fact_count})"
        )
