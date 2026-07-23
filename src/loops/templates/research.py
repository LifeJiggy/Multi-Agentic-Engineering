"""Research loop pattern for the Multi-Agent Engineering System.

Provides a reusable research loop template that orchestrates
iterative research with source gathering, synthesis, verification,
and refinement cycles. Designed for deep research tasks that
require multiple passes of information collection and analysis.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class ResearchPhase(Enum):
    """Phases of the research loop."""
    SEED = "seed"
    EXPLORE = "explore"
    SYNTHESIZE = "synthesize"
    VERIFY = "verify"
    REFINE = "refine"
    REPORT = "report"


class SourceQuality(Enum):
    """Quality rating for sources."""
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    UNVERIFIED = "unverified"


@dataclass
class ResearchSource:
    """A source of information gathered during research."""
    source_id: str = ""
    url: str = ""
    title: str = ""
    content: str = ""
    quality: SourceQuality = SourceQuality.UNVERIFIED
    relevance_score: float = 0.0
    retrieved_at: datetime = field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "url": self.url,
            "title": self.title,
            "content_length": len(self.content),
            "quality": self.quality.value,
            "relevance_score": self.relevance_score,
            "retrieved_at": self.retrieved_at.isoformat(),
        }


@dataclass
class ResearchFinding:
    """A finding extracted from research sources."""
    finding_id: str = ""
    statement: str = ""
    evidence: List[str] = field(default_factory=list)
    source_ids: List[str] = field(default_factory=list)
    confidence: float = 0.0
    verified: bool = False
    contradictions: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "statement": self.statement,
            "evidence_count": len(self.evidence),
            "source_count": len(self.source_ids),
            "confidence": self.confidence,
            "verified": self.verified,
        }


@dataclass
class ResearchState:
    """Complete state of the research loop."""
    query: str = ""
    phase: ResearchPhase = ResearchPhase.SEED
    iteration: int = 0
    sources: List[ResearchSource] = field(default_factory=list)
    findings: List[ResearchFinding] = field(default_factory=list)
    hypotheses: List[str] = field(default_factory=list)
    refined_query: str = ""
    report: str = ""
    angles_explored: List[str] = field(default_factory=list)
    coverage_score: float = 0.0
    confidence_score: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query": self.query,
            "phase": self.phase.value,
            "iteration": self.iteration,
            "source_count": len(self.sources),
            "finding_count": len(self.findings),
            "hypothesis_count": len(self.hypotheses),
            "coverage_score": self.coverage_score,
            "confidence_score": self.confidence_score,
            "angles_explored": self.angles_explored,
        }


@dataclass
class ResearchConfig:
    """Configuration for the research loop."""
    max_iterations: int = 10
    max_sources_per_iteration: int = 10
    min_sources_total: int = 20
    min_findings: int = 5
    coverage_threshold: float = 0.8
    confidence_threshold: float = 0.7
    timeout_seconds: float = 600.0
    dedup_sources: bool = True
    auto_refine_query: bool = True
    verify_each_finding: bool = True
    max_concurrent_fetches: int = 5


class ResearchLoop:
    """Research loop pattern for iterative information gathering.

    Orchestrates the research process through phases: seed (understand
    the query), explore (gather sources), synthesize (extract findings),
    verify (cross-check), refine (improve focus), and report (compile).

    Usage::

        research = ResearchLoop(config=ResearchConfig(max_iterations=5))
        result = await research.run("What are the latest advances in LLM safety?")
    """

    def __init__(
        self,
        config: Optional[ResearchConfig] = None,
        search_fn: Optional[Callable[..., Any]] = None,
        fetch_fn: Optional[Callable[..., Any]] = None,
        synthesize_fn: Optional[Callable[..., Any]] = None,
        verify_fn: Optional[Callable[..., Any]] = None,
        report_fn: Optional[Callable[..., Any]] = None,
    ) -> None:
        self._config = config or ResearchConfig()
        self._search_fn = search_fn
        self._fetch_fn = fetch_fn
        self._synthesize_fn = synthesize_fn
        self._verify_fn = verify_fn
        self._report_fn = report_fn
        self._state = ResearchState()
        self._start_time: Optional[float] = None
        self._phase_history: List[Tuple[ResearchPhase, float]] = []
        self._callbacks: List[Callable[[str, ResearchState], None]] = []

    @property
    def state(self) -> ResearchState:
        return self._state

    @property
    def config(self) -> ResearchConfig:
        return self._config

    def on_phase_change(self, callback: Callable[[str, ResearchState], None]) -> None:
        self._callbacks.append(callback)

    def _notify(self, event: str) -> None:
        for cb in self._callbacks:
            try:
                cb(event, self._state)
            except Exception as e:
                logger.error("Callback error: %s", e)

    def _elapsed(self) -> float:
        if self._start_time is None:
            return 0.0
        return time.time() - self._start_time

    def _check_timeout(self) -> bool:
        return self._elapsed() >= self._config.timeout_seconds

    def _calculate_coverage(self) -> float:
        if not self._state.sources:
            return 0.0
        unique_domains = len(set(
            s.url.split("//")[-1].split("/")[0] if "//" in s.url else s.url
            for s in self._state.sources
        ))
        domain_score = min(unique_domains / 10.0, 1.0)
        quality_score = sum(
            1.0 if s.quality == SourceQuality.HIGH else
            0.6 if s.quality == SourceQuality.MEDIUM else 0.2
            for s in self._state.sources
        ) / max(len(self._state.sources), 1)
        finding_score = min(len(self._state.findings) / max(self._config.min_findings, 1), 1.0)
        return (domain_score * 0.3 + quality_score * 0.3 + finding_score * 0.4)

    def _calculate_confidence(self) -> float:
        if not self._state.findings:
            return 0.0
        verified_count = sum(1 for f in self._state.findings if f.verified)
        avg_confidence = sum(f.confidence for f in self._state.findings) / len(self._state.findings)
        verification_bonus = verified_count / max(len(self._state.findings), 1) * 0.2
        return min(avg_confidence + verification_bonus, 1.0)

    async def _transition(self, phase: ResearchPhase) -> None:
        old_phase = self._state.phase
        self._state.phase = phase
        self._phase_history.append((phase, self._elapsed()))
        logger.info("Research phase: %s -> %s (iter=%d)", old_phase.value, phase.value, self._state.iteration)
        self._notify(f"phase_{phase.value}")

    async def _phase_seed(self) -> None:
        """Seed phase: understand the query and plan exploration."""
        await self._transition(ResearchPhase.SEED)
        if not self._state.refined_query:
            self._state.refined_query = self._state.query
        if self._search_fn:
            angles = await self._search_fn(self._state.query, action="angles")
            if isinstance(angles, list):
                self._state.hypotheses = angles
        logger.info("Seed complete: %d angles identified", len(self._state.hypotheses))

    async def _phase_explore(self) -> None:
        """Explore phase: gather sources."""
        await self._transition(ResearchPhase.EXPLORE)
        new_sources: List[ResearchSource] = []
        if self._search_fn:
            results = await self._search_fn(
                self._state.refined_query,
                action="search",
                max_results=self._config.max_sources_per_iteration,
            )
            if isinstance(results, list):
                for item in results:
                    source = ResearchSource(
                        source_id=item.get("id", ""),
                        url=item.get("url", ""),
                        title=item.get("title", ""),
                        content=item.get("content", ""),
                        quality=SourceQuality(item.get("quality", "unverified")),
                        relevance_score=item.get("relevance", 0.0),
                    )
                    new_sources.append(source)
        if self._fetch_fn:
            fetch_tasks = []
            for source in new_sources:
                if source.content and not source.url:
                    continue
                fetch_tasks.append(self._fetch_source(source))
            if fetch_tasks:
                results = await asyncio.gather(*fetch_tasks, return_exceptions=True)
                for i, result in enumerate(results):
                    if isinstance(result, ResearchSource):
                        new_sources[i] = result
        if self._config.dedup_sources:
            existing_urls = {s.url for s in self._state.sources}
            new_sources = [s for s in new_sources if s.url not in existing_urls]
        self._state.sources.extend(new_sources)
        logger.info("Explored: %d new sources (total: %d)", len(new_sources), len(self._state.sources))

    async def _fetch_source(self, source: ResearchSource) -> ResearchSource:
        """Fetch content for a source."""
        if self._fetch_fn:
            try:
                result = await self._fetch_fn(source.url)
                if isinstance(result, dict):
                    source.content = result.get("content", source.content)
                    source.title = result.get("title", source.title)
                elif isinstance(result, str):
                    source.content = result
            except Exception as e:
                logger.warning("Fetch failed for %s: %s", source.url, e)
        return source

    async def _phase_synthesize(self) -> None:
        """Synthesize phase: extract findings from sources."""
        await self._transition(ResearchPhase.SYNTHESIZE)
        if self._synthesize_fn:
            try:
                result = await self._synthesize_fn(
                    sources=[s.to_dict() for s in self._state.sources],
                    query=self._state.query,
                    existing_findings=[f.to_dict() for f in self._state.findings],
                )
                if isinstance(result, dict):
                    new_findings = result.get("findings", [])
                    for f in new_findings:
                        finding = ResearchFinding(
                            statement=f.get("statement", ""),
                            evidence=f.get("evidence", []),
                            source_ids=f.get("source_ids", []),
                            confidence=f.get("confidence", 0.5),
                        )
                        self._state.findings.append(finding)
            except Exception as e:
                logger.error("Synthesis error: %s", e)
        self._state.coverage_score = self._calculate_coverage()
        self._state.confidence_score = self._calculate_confidence()
        logger.info("Synthesized: %d findings (coverage=%.2f, confidence=%.2f)",
                     len(self._state.findings), self._state.coverage_score, self._state.confidence_score)

    async def _phase_verify(self) -> None:
        """Verify phase: cross-check findings."""
        await self._transition(ResearchPhase.VERIFY)
        if not self._config.verify_each_finding or not self._verify_fn:
            for finding in self._state.findings:
                finding.verified = True
                finding.confidence = min(finding.confidence + 0.1, 1.0)
            return
        for finding in self._state.findings:
            if finding.verified:
                continue
            try:
                result = await self._verify_fn(
                    statement=finding.statement,
                    sources=[s.to_dict() for s in self._state.sources if s.source_id in finding.source_ids],
                )
                if isinstance(result, dict):
                    finding.verified = result.get("verified", False)
                    finding.confidence = result.get("confidence", finding.confidence)
                    finding.contradictions = result.get("contradictions", [])
            except Exception as e:
                logger.warning("Verification error for finding: %s", e)
        self._state.confidence_score = self._calculate_confidence()

    async def _phase_refine(self) -> None:
        """Refine phase: improve query and focus."""
        await self._transition(ResearchPhase.REFINE)
        gaps = self._identify_gaps()
        if gaps and self._config.auto_refine_query:
            self._state.refined_query = f"{self._state.query} {' '.join(gaps[:3])}"
            self._state.angles_explored.extend(gaps)
        if self._search_fn and self._state.findings:
            try:
                result = await self._search_fn(
                    self._state.query,
                    action="refine",
                    findings=[f.statement for f in self._state.findings],
                    gaps=gaps,
                )
                if isinstance(result, dict):
                    new_hypotheses = result.get("hypotheses", [])
                    self._state.hypotheses.extend(new_hypotheses)
            except Exception as e:
                logger.warning("Refine error: %s", e)
        logger.info("Refined query: %s", self._state.refined_query)

    def _identify_gaps(self) -> List[str]:
        """Identify gaps in the research."""
        gaps: List[str] = []
        if len(self._state.sources) < self._config.min_sources_total:
            gaps.append("more sources needed")
        if len(self._state.findings) < self._config.min_findings:
            gaps.append("more findings needed")
        low_conf = [f for f in self._state.findings if f.confidence < 0.5]
        if low_conf:
            gaps.append(f"{len(low_conf)} low-confidence findings")
        unverified = [f for f in self._state.findings if not f.verified]
        if unverified:
            gaps.append(f"{len(unverified)} unverified findings")
        return gaps

    async def _phase_report(self) -> None:
        """Report phase: compile final report."""
        await self._transition(ResearchPhase.REPORT)
        if self._report_fn:
            try:
                result = await self._report_fn(
                    query=self._state.query,
                    sources=[s.to_dict() for s in self._state.sources],
                    findings=[f.to_dict() for f in self._state.findings],
                    coverage=self._state.coverage_score,
                    confidence=self._state.confidence_score,
                )
                if isinstance(result, str):
                    self._state.report = result
                elif isinstance(result, dict):
                    self._state.report = result.get("report", "")
            except Exception as e:
                logger.error("Report generation error: %s", e)

    async def run(self, query: str) -> ResearchState:
        """Run the full research loop.

        Args:
            query: The research question to investigate.

        Returns:
            ResearchState with all gathered sources, findings, and report.
        """
        self._state = ResearchState(query=query)
        self._start_time = time.time()

        logger.info("Research started: %s", query[:100])
        await self._phase_seed()

        while self._state.iteration < self._config.max_iterations:
            if self._check_timeout():
                logger.warning("Research timed out after %.0fs", self._elapsed())
                break
            self._state.iteration += 1
            await self._phase_explore()
            await self._phase_synthesize()
            if self._verify_fn:
                await self._phase_verify()
            if self._state.coverage_score >= self._config.coverage_threshold:
                if self._state.confidence_score >= self._config.confidence_threshold:
                    logger.info("Coverage and confidence thresholds met")
                    break
            if self._state.iteration < self._config.max_iterations:
                await self._phase_refine()

        await self._phase_report()

        logger.info("Research complete: %d sources, %d findings, coverage=%.2f, confidence=%.2f",
                     len(self._state.sources), len(self._state.findings),
                     self._state.coverage_score, self._state.confidence_score)
        return self._state

    def get_summary(self) -> Dict[str, Any]:
        summary = self._state.to_dict()
        summary["elapsed_seconds"] = round(self._elapsed(), 2)
        summary["phase_history"] = [
            {"phase": p.value, "time": round(t, 2)}
            for p, t in self._phase_history
        ]
        return summary
