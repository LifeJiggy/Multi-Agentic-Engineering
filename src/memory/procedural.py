"""Procedural memory — learned procedures and operational knowledge.

Procedural memory stores how to do things: workflows, patterns, recipes,
and operational procedures. Unlike semantic memory (facts), procedural memory
captures action sequences, decision trees, and learned optimizations that
agents can recall and apply to new situations.
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

from .base import (
    BaseMemory,
    MemoryConfig,
    MemoryEntry,
    MemoryEvictionStrategy,
    MemoryPriority,
    MemorySearchResult,
    MemoryType,
)

logger = logging.getLogger(__name__)


class ProcedureStatus(Enum):
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    ARCHIVED = "archived"


class StepType(Enum):
    ACTION = "action"
    DECISION = "decision"
    PARALLEL = "parallel"
    LOOP = "loop"
    CONDITIONAL = "conditional"
    SUBPROCEDURE = "subprocedure"


@dataclass
class ProcedureStep:
    step_id: str
    step_type: StepType
    description: str
    action: Optional[str] = None
    tool: Optional[str] = None
    parameters: Dict[str, Any] = field(default_factory=dict)
    conditions: List[Dict[str, Any]] = field(default_factory=list)
    branches: Dict[str, str] = field(default_factory=dict)
    loop_config: Optional[Dict[str, Any]] = None
    subprocedure_id: Optional[str] = None
    expected_output: Optional[str] = None
    error_handling: Optional[Dict[str, Any]] = None
    timeout_seconds: Optional[float] = None
    retries: int = 0
    tags: Set[str] = field(default_factory=set)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "step_type": self.step_type.value,
            "description": self.description,
            "action": self.action,
            "tool": self.tool,
            "parameters": self.parameters,
            "conditions": self.conditions,
            "branches": self.branches,
            "loop_config": self.loop_config,
            "subprocedure_id": self.subprocedure_id,
            "expected_output": self.expected_output,
            "error_handling": self.error_handling,
            "timeout_seconds": self.timeout_seconds,
            "retries": self.retries,
            "tags": list(self.tags),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> ProcedureStep:
        return cls(
            step_id=data["step_id"],
            step_type=StepType(data["step_type"]),
            description=data["description"],
            action=data.get("action"),
            tool=data.get("tool"),
            parameters=data.get("parameters", {}),
            conditions=data.get("conditions", []),
            branches=data.get("branches", {}),
            loop_config=data.get("loop_config"),
            subprocedure_id=data.get("subprocedure_id"),
            expected_output=data.get("expected_output"),
            error_handling=data.get("error_handling"),
            timeout_seconds=data.get("timeout_seconds"),
            retries=data.get("retries", 0),
            tags=set(data.get("tags", [])),
        )


@dataclass
class Procedure:
    procedure_id: str
    name: str
    description: str
    status: ProcedureStatus = ProcedureStatus.DRAFT
    steps: List[ProcedureStep] = field(default_factory=list)
    input_schema: Dict[str, Any] = field(default_factory=dict)
    output_schema: Dict[str, Any] = field(default_factory=dict)
    prerequisites: List[str] = field(default_factory=list)
    tags: Set[str] = field(default_factory=set)
    category: str = "general"
    version: int = 1
    created_at: datetime = field(default_factory=datetime.utcnow)
    updated_at: datetime = field(default_factory=datetime.utcnow)
    executed_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    avg_duration_seconds: float = 0.0
    avg_success_rate: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    learned_from: List[str] = field(default_factory=list)

    @property
    def success_rate(self) -> float:
        total = self.success_count + self.failure_count
        return self.success_count / total if total > 0 else 0.0

    @property
    def step_count(self) -> int:
        return len(self.steps)

    def get_step(self, step_id: str) -> Optional[ProcedureStep]:
        for step in self.steps:
            if step.step_id == step_id:
                return step
        return None

    def get_next_step(self, current_step_id: str) -> Optional[ProcedureStep]:
        for i, step in enumerate(self.steps):
            if step.step_id == current_step_id and i + 1 < len(self.steps):
                return self.steps[i + 1]
        return None

    def add_step(self, step: ProcedureStep, after_step_id: Optional[str] = None) -> None:
        if after_step_id:
            for i, existing in enumerate(self.steps):
                if existing.step_id == after_step_id:
                    self.steps.insert(i + 1, step)
                    return
        self.steps.append(step)

    def remove_step(self, step_id: str) -> bool:
        for i, step in enumerate(self.steps):
            if step.step_id == step_id:
                self.steps.pop(i)
                return True
        return False

    def activate(self) -> None:
        self.status = ProcedureStatus.ACTIVE
        self.updated_at = datetime.utcnow()

    def deprecate(self) -> None:
        self.status = ProcedureStatus.DEPRECATED
        self.updated_at = datetime.utcnow()

    def archive(self) -> None:
        self.status = ProcedureStatus.ARCHIVED
        self.updated_at = datetime.utcnow()

    def record_execution(self, success: bool, duration_seconds: float) -> None:
        self.executed_count += 1
        if success:
            self.success_count += 1
        else:
            self.failure_count += 1
        total = self.success_count + self.failure_count
        self.avg_success_rate = self.success_count / total if total > 0 else 0.0
        n = self.executed_count
        self.avg_duration_seconds = (
            (self.avg_duration_seconds * (n - 1) + duration_seconds) / n
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "procedure_id": self.procedure_id,
            "name": self.name,
            "description": self.description,
            "status": self.status.value,
            "steps": [s.to_dict() for s in self.steps],
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
            "prerequisites": self.prerequisites,
            "tags": list(self.tags),
            "category": self.category,
            "version": self.version,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "executed_count": self.executed_count,
            "success_count": self.success_count,
            "failure_count": self.failure_count,
            "avg_duration_seconds": self.avg_duration_seconds,
            "avg_success_rate": self.avg_success_rate,
            "metadata": self.metadata,
            "learned_from": self.learned_from,
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> Procedure:
        steps = [ProcedureStep.from_dict(s) for s in data.get("steps", [])]
        return cls(
            procedure_id=data["procedure_id"],
            name=data["name"],
            description=data["description"],
            status=ProcedureStatus(data.get("status", "draft")),
            steps=steps,
            input_schema=data.get("input_schema", {}),
            output_schema=data.get("output_schema", {}),
            prerequisites=data.get("prerequisites", []),
            tags=set(data.get("tags", [])),
            category=data.get("category", "general"),
            version=data.get("version", 1),
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
            executed_count=data.get("executed_count", 0),
            success_count=data.get("success_count", 0),
            failure_count=data.get("failure_count", 0),
            avg_duration_seconds=data.get("avg_duration_seconds", 0.0),
            avg_success_rate=data.get("avg_success_rate", 0.0),
            metadata=data.get("metadata", {}),
            learned_from=data.get("learned_from", []),
        )


@dataclass
class ProcedureExecution:
    execution_id: str
    procedure_id: str
    started_at: datetime
    completed_at: Optional[datetime] = None
    status: str = "running"
    current_step_index: int = 0
    step_results: List[Dict[str, Any]] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    input_data: Dict[str, Any] = field(default_factory=dict)
    output_data: Dict[str, Any] = field(default_factory=dict)
    duration_seconds: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "execution_id": self.execution_id,
            "procedure_id": self.procedure_id,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "status": self.status,
            "current_step_index": self.current_step_index,
            "step_results": self.step_results,
            "errors": self.errors,
            "input_data": self.input_data,
            "output_data": self.output_data,
            "duration_seconds": self.duration_seconds,
        }


@dataclass
class ProceduralStats:
    total_procedures: int = 0
    active_procedures: int = 0
    total_executions: int = 0
    avg_success_rate: float = 0.0
    avg_steps_per_procedure: float = 0.0
    categories: Dict[str, int] = field(default_factory=dict)
    most_used_procedure: Optional[str] = None
    highest_success_rate: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_procedures": self.total_procedures,
            "active_procedures": self.active_procedures,
            "total_executions": self.total_executions,
            "avg_success_rate": self.avg_success_rate,
            "avg_steps_per_procedure": self.avg_steps_per_procedure,
            "categories": self.categories,
            "most_used_procedure": self.most_used_procedure,
            "highest_success_rate": self.highest_success_rate,
        }


class ProceduralMemory(BaseMemory):
    def __init__(
        self,
        config: Optional[MemoryConfig] = None,
        max_procedures: int = 5000,
    ):
        if config is None:
            config = MemoryConfig(
                memory_type=MemoryType.PROCEDURAL,
                max_entries=max_procedures,
                max_size_bytes=50 * 1024 * 1024,
                eviction_strategy=MemoryEvictionStrategy.LFU,
            )
        super().__init__(config)
        self._procedures: Dict[str, Procedure] = {}
        self._category_index: Dict[str, Set[str]] = defaultdict(set)
        self._tag_index: Dict[str, Set[str]] = defaultdict(set)
        self._status_index: Dict[ProcedureStatus, Set[str]] = defaultdict(set)
        self._name_index: Dict[str, str] = {}
        self._executions: Dict[str, ProcedureExecution] = {}
        self._execution_history: Dict[str, List[str]] = defaultdict(list)

    @property
    def stats(self) -> ProceduralStats:
        return self._compute_stats()

    def store_procedure(
        self,
        procedure_id: str,
        name: str,
        description: str,
        steps: Optional[List[ProcedureStep]] = None,
        category: str = "general",
        tags: Optional[Set[str]] = None,
        input_schema: Optional[Dict[str, Any]] = None,
        output_schema: Optional[Dict[str, Any]] = None,
        prerequisites: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Procedure:
        procedure = Procedure(
            procedure_id=procedure_id,
            name=name,
            description=description,
            steps=steps or [],
            category=category,
            tags=tags or set(),
            input_schema=input_schema or {},
            output_schema=output_schema or {},
            prerequisites=prerequisites or [],
            metadata=metadata or {},
        )
        self._procedures[procedure_id] = procedure
        self._category_index[category].add(procedure_id)
        for tag in procedure.tags:
            self._tag_index[tag].add(procedure_id)
        self._status_index[ProcedureStatus.DRAFT].add(procedure_id)
        self._name_index[name.lower()] = procedure_id
        self.store(
            key=f"procedure:{procedure_id}",
            value=procedure.to_dict(),
            priority=MemoryPriority.HIGH,
            tags=procedure.tags,
            metadata={"type": "procedure", "category": category},
        )
        return procedure

    def get_procedure(self, procedure_id: str) -> Optional[Procedure]:
        return self._procedures.get(procedure_id)

    def get_procedure_by_name(self, name: str) -> Optional[Procedure]:
        pid = self._name_index.get(name.lower())
        if pid:
            return self._procedures.get(pid)
        return None

    def update_procedure(
        self,
        procedure_id: str,
        name: Optional[str] = None,
        description: Optional[str] = None,
        steps: Optional[List[ProcedureStep]] = None,
        category: Optional[str] = None,
        tags: Optional[Set[str]] = None,
    ) -> Optional[Procedure]:
        procedure = self._procedures.get(procedure_id)
        if procedure is None:
            return None
        if name is not None:
            self._name_index.pop(procedure.name.lower(), None)
            procedure.name = name
            self._name_index[name.lower()] = procedure_id
        if description is not None:
            procedure.description = description
        if steps is not None:
            procedure.steps = steps
        if category is not None:
            self._category_index[procedure.category].discard(procedure_id)
            procedure.category = category
            self._category_index[category].add(procedure_id)
        if tags is not None:
            for old_tag in procedure.tags:
                self._tag_index[old_tag].discard(procedure_id)
            procedure.tags = tags
            for tag in tags:
                self._tag_index[tag].add(procedure_id)
        procedure.version += 1
        procedure.updated_at = datetime.utcnow()
        self._update_base_entry(procedure)
        return procedure

    def delete_procedure(self, procedure_id: str) -> bool:
        procedure = self._procedures.pop(procedure_id, None)
        if procedure is None:
            return False
        self._category_index[procedure.category].discard(procedure_id)
        for tag in procedure.tags:
            self._tag_index[tag].discard(procedure_id)
        self._status_index[procedure.status].discard(procedure_id)
        self._name_index.pop(procedure.name.lower(), None)
        self.delete(f"procedure:{procedure_id}")
        return True

    def activate_procedure(self, procedure_id: str) -> Optional[Procedure]:
        procedure = self._procedures.get(procedure_id)
        if procedure is None:
            return None
        self._status_index[procedure.status].discard(procedure_id)
        procedure.activate()
        self._status_index[ProcedureStatus.ACTIVE].add(procedure_id)
        self._update_base_entry(procedure)
        return procedure

    def deprecate_procedure(self, procedure_id: str) -> Optional[Procedure]:
        procedure = self._procedures.get(procedure_id)
        if procedure is None:
            return None
        self._status_index[procedure.status].discard(procedure_id)
        procedure.deprecate()
        self._status_index[ProcedureStatus.DEPRECATED].add(procedure_id)
        self._update_base_entry(procedure)
        return procedure

    def start_execution(
        self,
        procedure_id: str,
        input_data: Optional[Dict[str, Any]] = None,
    ) -> Optional[ProcedureExecution]:
        procedure = self._procedures.get(procedure_id)
        if procedure is None:
            return None
        import uuid
        execution = ProcedureExecution(
            execution_id=str(uuid.uuid4()),
            procedure_id=procedure_id,
            started_at=datetime.utcnow(),
            input_data=input_data or {},
        )
        self._executions[execution.execution_id] = execution
        self._execution_history[procedure_id].append(execution.execution_id)
        return execution

    def record_step_result(
        self,
        execution_id: str,
        step_index: int,
        success: bool,
        output: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        duration_ms: Optional[float] = None,
    ) -> Optional[ProcedureExecution]:
        execution = self._executions.get(execution_id)
        if execution is None:
            return None
        result = {
            "step_index": step_index,
            "success": success,
            "output": output or {},
            "error": error,
            "duration_ms": duration_ms,
            "timestamp": datetime.utcnow().isoformat(),
        }
        execution.step_results.append(result)
        execution.current_step_index = step_index + 1
        if error:
            execution.errors.append(error)
        return execution

    def complete_execution(
        self,
        execution_id: str,
        success: bool,
        output_data: Optional[Dict[str, Any]] = None,
    ) -> Optional[ProcedureExecution]:
        execution = self._executions.get(execution_id)
        if execution is None:
            return None
        execution.completed_at = datetime.utcnow()
        execution.status = "completed" if success else "failed"
        execution.duration_seconds = (
            execution.completed_at - execution.started_at
        ).total_seconds()
        execution.output_data = output_data or {}
        procedure = self._procedures.get(execution.procedure_id)
        if procedure:
            procedure.record_execution(success, execution.duration_seconds)
            self._update_base_entry(procedure)
        return execution

    def search(
        self,
        query: str,
        limit: int = 10,
        memory_type: Optional[MemoryType] = None,
        tags: Optional[Set[str]] = None,
        min_priority: Optional[MemoryPriority] = None,
        category: Optional[str] = None,
        status: Optional[ProcedureStatus] = None,
    ) -> List[MemorySearchResult]:
        results: List[MemorySearchResult] = []
        query_lower = query.lower()
        for pid, procedure in self._procedures.items():
            if status and procedure.status != status:
                continue
            if category and procedure.category != category:
                continue
            if tags and not procedure.tags.intersection(tags):
                continue
            score = 0.0
            if query_lower in procedure.name.lower():
                score = 1.0
            elif query_lower in procedure.description.lower():
                score = 0.8
            elif any(word in procedure.name.lower() for word in query_lower.split()):
                score = 0.5
            if procedure.executed_count > 0:
                score = max(score, 0.3) * (1 + min(procedure.executed_count / 100, 0.5))
            if score > 0:
                entry = MemoryEntry(
                    key=f"procedure:{pid}",
                    value=procedure.to_dict(),
                    memory_type=MemoryType.PROCEDURAL,
                    priority=MemoryPriority.HIGH if procedure.status == ProcedureStatus.ACTIVE else MemoryPriority.NORMAL,
                )
                results.append(MemorySearchResult(entry=entry, score=score))
        results.sort(key=lambda r: r.score, reverse=True)
        return results[:limit]

    def search_by_category(self, category: str) -> List[Procedure]:
        keys = self._category_index.get(category, set())
        return [self._procedures[k] for k in keys if k in self._procedures]

    def search_by_tag(self, tag: str) -> List[Procedure]:
        keys = self._tag_index.get(tag, set())
        return [self._procedures[k] for k in keys if k in self._procedures]

    def get_active_procedures(self) -> List[Procedure]:
        keys = self._status_index.get(ProcedureStatus.ACTIVE, set())
        return [self._procedures[k] for k in keys if k in self._procedures]

    def get_most_used(self, limit: int = 10) -> List[Procedure]:
        procedures = list(self._procedures.values())
        procedures.sort(key=lambda p: p.executed_count, reverse=True)
        return procedures[:limit]

    def get_highest_success_rate(self, min_executions: int = 5, limit: int = 10) -> List[Procedure]:
        procedures = [
            p for p in self._procedures.values()
            if p.executed_count >= min_executions
        ]
        procedures.sort(key=lambda p: p.avg_success_rate, reverse=True)
        return procedures[:limit]

    def get_execution_history(self, procedure_id: str) -> List[ProcedureExecution]:
        exec_ids = self._execution_history.get(procedure_id, [])
        return [self._executions[eid] for eid in exec_ids if eid in self._executions]

    def list_categories(self) -> List[str]:
        return list(self._category_index.keys())

    def list_tags(self) -> List[str]:
        return list(self._tag_index.keys())

    def _update_base_entry(self, procedure: Procedure) -> None:
        key = f"procedure:{procedure.procedure_id}"
        entry = self._entries.get(key)
        if entry:
            entry.value = procedure.to_dict()
            entry.updated_at = datetime.utcnow()
            entry.version += 1

    def _compute_stats(self) -> ProceduralStats:
        stats = ProceduralStats()
        stats.total_procedures = len(self._procedures)
        stats.active_procedures = len(self._status_index.get(ProcedureStatus.ACTIVE, set()))
        stats.total_executions = len(self._executions)
        stats.categories = {cat: len(pids) for cat, pids in self._category_index.items()}
        step_counts = [p.step_count for p in self._procedures.values()]
        if step_counts:
            stats.avg_steps_per_procedure = sum(step_counts) / len(step_counts)
        success_rates = [p.avg_success_rate for p in self._procedures.values() if p.executed_count > 0]
        if success_rates:
            stats.avg_success_rate = sum(success_rates) / len(success_rates)
        if self._procedures:
            most_used = max(self._procedures.values(), key=lambda p: p.executed_count)
            stats.most_used_procedure = most_used.procedure_id
        high_rate = [
            p for p in self._procedures.values()
            if p.executed_count >= 5
        ]
        if high_rate:
            best = max(high_rate, key=lambda p: p.avg_success_rate)
            stats.highest_success_rate = best.procedure_id
        return stats

    def to_dict(self) -> Dict[str, Any]:
        base = super().to_dict()
        base["procedures"] = {pid: p.to_dict() for pid, p in self._procedures.items()}
        base["stats"] = self._compute_stats().to_dict()
        return base

    def __repr__(self) -> str:
        stats = self._compute_stats()
        return (
            f"ProceduralMemory("
            f"procedures={stats.total_procedures}, "
            f"active={stats.active_procedures}, "
            f"executions={stats.total_executions})"
        )
