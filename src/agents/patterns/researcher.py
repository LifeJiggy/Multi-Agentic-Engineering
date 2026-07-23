"""Research pattern implementation for the Multi-Agent Engineering System.

Provides an iterative information gathering, source evaluation, and
synthesis pattern that can be composed with any agent.
"""

from __future__ import annotations

import abc
import json
import logging
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Tuple,
    Union,
)

from src.agents.base import (
    AgentConfig,
    AgentResult,
    AgentState,
    BaseAgent,
    CheckpointData,
    EventPayload,
)

logger = logging.getLogger(__name__)


class SourceType(Enum):
    """Type of information source."""

    WEB = auto()
    DOCUMENT = auto()
    DATABASE = auto()
    API = auto()
    EXPERT = auto()
    LLM = auto()
    CODE = auto()
    UNKNOWN = auto()


@dataclass
class Source:
    """An information source for research."""

    source_id: str
    source_type: SourceType
    url_or_path: str = ""
    title: str = ""
    content: str = ""
    credibility_score: float = 0.5
    relevance_score: float = 0.0
    retrieval_time: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)
    retrieved_at: float = field(default_factory=time.time)

    @property
    def quality_score(self) -> float:
        return self.credibility_score * 0.6 + self.relevance_score * 0.4

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "type": self.source_type.name,
            "title": self.title[:100],
            "credibility": round(self.credibility_score, 3),
            "relevance": round(self.relevance_score, 3),
            "quality": round(self.quality_score, 3),
        }


@dataclass
class Finding:
    """A research finding from a source."""

    finding_id: str
    source_id: str
    claim: str
    evidence: str = ""
    confidence: float = 0.5
    supporting_sources: List[str] = field(default_factory=list)
    contradicting_sources: List[str] = field(default_factory=list)
    timestamp: float = field(default_factory=time.time)

    @property
    def net_confidence(self) -> float:
        boost = len(self.supporting_sources) * 0.1
        penalty = len(self.contradicting_sources) * 0.15
        return max(0.0, min(1.0, self.confidence + boost - penalty))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "finding_id": self.finding_id,
            "source_id": self.source_id,
            "claim": self.claim[:200],
            "confidence": round(self.net_confidence, 3),
            "supporting": len(self.supporting_sources),
            "contradicting": len(self.contradicting_sources),
        }


@dataclass
class ResearchQuery:
    """A research query with metadata."""

    query_id: str
    query_text: str
    intent: str = "explore"
    keywords: List[str] = field(default_factory=list)
    depth: int = 3
    breadth: int = 5
    status: str = "pending"
    results: List[Finding] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "query_id": self.query_id,
            "query": self.query_text,
            "intent": self.intent,
            "status": self.status,
            "results_count": len(self.results),
        }


@dataclass
class ResearchReport:
    """Final research report with synthesis."""

    report_id: str
    topic: str
    queries: List[ResearchQuery] = field(default_factory=list)
    sources: List[Source] = field(default_factory=list)
    findings: List[Finding] = field(default_factory=list)
    synthesis: str = ""
    confidence_score: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def total_sources(self) -> int:
        return len(self.sources)

    @property
    def high_confidence_findings(self) -> List[Finding]:
        return [f for f in self.findings if f.net_confidence >= 0.7]

    @property
    def contradicting_findings(self) -> List[Finding]:
        return [f for f in self.findings if f.contradicting_sources]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "report_id": self.report_id,
            "topic": self.topic,
            "total_sources": self.total_sources,
            "total_findings": len(self.findings),
            "high_confidence": len(self.high_confidence_findings),
            "contradictions": len(self.contradicting_findings),
            "confidence": round(self.confidence_score, 3),
        }


class SourceRetriever:
    """Retrieves information from various sources."""

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        web_fetcher: Optional[Callable[[str], str]] = None,
    ) -> None:
        self._llm_fn = llm_fn
        self._web_fetcher = web_fetcher

    def retrieve(
        self,
        query: str,
        source_types: Optional[List[SourceType]] = None,
        max_sources: int = 5,
    ) -> List[Source]:
        if source_types is None:
            source_types = [SourceType.LLM]

        sources = []
        for st in source_types:
            if st == SourceType.LLM and self._llm_fn:
                source = self._retrieve_from_llm(query)
                if source:
                    sources.append(source)
            elif st == SourceType.WEB and self._web_fetcher:
                source = self._retrieve_from_web(query)
                if source:
                    sources.append(source)

        return sources[:max_sources]

    def _retrieve_from_llm(self, query: str) -> Optional[Source]:
        prompt = (
            f"Research query: {query}\n\n"
            "Provide information about this topic. Include key facts, "
            "details, and context.\n"
            'Respond with JSON: {"title": "<title>", "content": "<content>",'
            ' "credibility": <0.0-1.0>}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            return Source(
                source_id=str(uuid.uuid4())[:8],
                source_type=SourceType.LLM,
                title=parsed.get("title", query),
                content=parsed.get("content", ""),
                credibility_score=float(parsed.get("credibility", 0.7)),
            )
        except Exception as exc:
            logger.warning("LLM retrieval failed: %s", exc)
            return None

    def _retrieve_from_web(self, query: str) -> Optional[Source]:
        if self._web_fetcher is None:
            return None
        try:
            content = self._web_fetcher(query)
            return Source(
                source_id=str(uuid.uuid4())[:8],
                source_type=SourceType.WEB,
                title=query,
                content=content[:5000],
                credibility_score=0.6,
            )
        except Exception as exc:
            logger.warning("Web retrieval failed: %s", exc)
            return None


class SourceEvaluator:
    """Evaluates credibility and relevance of sources."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def evaluate(
        self,
        source: Source,
        query: str,
        existing_findings: Optional[List[Finding]] = None,
    ) -> Source:
        if self._llm_fn:
            return self._llm_evaluate(source, query, existing_findings)
        return self._heuristic_evaluate(source, query)

    def _heuristic_evaluate(self, source: Source, query: str) -> Source:
        content_lower = source.content.lower()
        query_words = set(query.lower().split())
        content_words = set(content_lower.split())

        overlap = query_words & content_words
        source.relevance_score = min(1.0, len(overlap) / max(1, len(query_words)))

        if len(source.content) > 500:
            source.credibility_score = min(1.0, source.credibility_score + 0.1)

        return source

    def _llm_evaluate(
        self,
        source: Source,
        query: str,
        existing_findings: Optional[List[Finding]] = None,
    ) -> Source:
        prompt = (
            f"Evaluate this source for the research query.\n"
            f"Query: {query}\n"
            f"Source title: {source.title}\n"
            f"Source content (first 500 chars): {source.content[:500]}\n\n"
            'Respond with JSON: {"credibility": <0.0-1.0>,'
            ' "relevance": <0.0-1.0>, "reasoning": "<text>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            source.credibility_score = float(parsed.get("credibility", 0.5))
            source.relevance_score = float(parsed.get("relevance", 0.5))
        except Exception as exc:
            logger.warning("LLM evaluation failed: %s", exc)
            source = self._heuristic_evaluate(source, query)
        return source


class FindingExtractor:
    """Extracts findings from sources."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def extract(
        self,
        source: Source,
        query: str,
        existing_findings: Optional[List[Finding]] = None,
    ) -> List[Finding]:
        if self._llm_fn:
            return self._llm_extract(source, query, existing_findings)
        return self._heuristic_extract(source)

    def _heuristic_extract(self, source: Source) -> List[Finding]:
        findings = []
        sentences = [s.strip() for s in source.content.split(".") if len(s.strip()) > 20]
        for i, sentence in enumerate(sentences[:5]):
            finding = Finding(
                finding_id=f"find_{source.source_id}_{i}",
                source_id=source.source_id,
                claim=sentence,
                evidence=sentence,
                confidence=source.credibility_score,
            )
            findings.append(finding)
        return findings

    def _llm_extract(
        self,
        source: Source,
        query: str,
        existing_findings: Optional[List[Finding]] = None,
    ) -> List[Finding]:
        existing_claims = ""
        if existing_findings:
            existing_claims = "Already known:\n" + "\n".join(
                f"- {f.claim[:100]}" for f in existing_findings[-5:]
            )

        prompt = (
            f"Extract key findings from this source for the query.\n"
            f"Query: {query}\n"
            f"Source: {source.title}\n"
            f"Content: {source.content[:2000]}\n\n"
            f"{existing_claims}\n\n"
            "Respond with JSON array:\n"
            '[{"claim": "<finding>", "evidence": "<supporting text>",'
            ' "confidence": <0.0-1.0>}]'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            findings = []
            for i, item in enumerate(parsed if isinstance(parsed, list) else []):
                finding = Finding(
                    finding_id=f"find_{source.source_id}_{i}",
                    source_id=source.source_id,
                    claim=item.get("claim", ""),
                    evidence=item.get("evidence", ""),
                    confidence=float(item.get("confidence", 0.5)),
                )
                findings.append(finding)
            return findings
        except Exception as exc:
            logger.warning("LLM extraction failed: %s", exc)
            return self._heuristic_extract(source)


class Synthesizer:
    """Synthesizes findings into a coherent report."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def synthesize(
        self,
        topic: str,
        findings: List[Finding],
        sources: List[Source],
    ) -> Tuple[str, float]:
        if self._llm_fn:
            return self._llm_synthesize(topic, findings, sources)
        return self._heuristic_synthesize(topic, findings)

    def _heuristic_synthesize(
        self, topic: str, findings: List[Finding]
    ) -> Tuple[str, float]:
        if not findings:
            return f"No findings for topic: {topic}", 0.0

        high_conf = [f for f in findings if f.net_confidence >= 0.6]
        claims = [f.claim for f in high_conf[:10]]
        synthesis = f"Research on '{topic}':\n\n"
        for i, claim in enumerate(claims, 1):
            synthesis += f"{i}. {claim}\n"

        avg_conf = sum(f.net_confidence for f in findings) / max(1, len(findings))
        return synthesis, avg_conf

    def _llm_synthesize(
        self, topic: str, findings: List[Finding], sources: List[Source]
    ) -> Tuple[str, float]:
        findings_text = "\n".join(
            f"- [{f.net_confidence:.2f}] {f.claim}" for f in findings[:15]
        )
        prompt = (
            f"Synthesize research findings on: {topic}\n\n"
            f"Findings:\n{findings_text}\n\n"
            "Create a comprehensive synthesis.\n"
            'Respond with JSON: {"synthesis": "<text>",'
            ' "confidence": <0.0-1.0>}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            return parsed.get("synthesis", ""), float(parsed.get("confidence", 0.5))
        except Exception as exc:
            logger.warning("LLM synthesis failed: %s", exc)
            return self._heuristic_synthesize(topic, findings)


class ResearchPattern:
    """Research pattern for iterative information gathering and synthesis.

    Executes a research loop: query -> retrieve -> evaluate -> extract -> repeat,
    then synthesizes findings into a report.
    """

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        web_fetcher: Optional[Callable[[str], str]] = None,
        max_iterations: int = 3,
        min_sources: int = 3,
        confidence_threshold: float = 0.7,
    ) -> None:
        self._llm_fn = llm_fn
        self._max_iterations = max_iterations
        self._min_sources = min_sources
        self._confidence_threshold = confidence_threshold

        self._retriever = SourceRetriever(llm_fn=llm_fn, web_fetcher=web_fetcher)
        self._evaluator = SourceEvaluator(llm_fn=llm_fn)
        self._extractor = FindingExtractor(llm_fn=llm_fn)
        self._synthesizer = Synthesizer(llm_fn=llm_fn)

        self._report: Optional[ResearchReport] = None
        self._queries: List[ResearchQuery] = []

    @property
    def report(self) -> Optional[ResearchReport]:
        return self._report

    def generate_queries(self, topic: str) -> List[ResearchQuery]:
        if self._llm_fn:
            return self._llm_generate_queries(topic)
        return self._heuristic_generate_queries(topic)

    def _heuristic_generate_queries(self, topic: str) -> List[ResearchQuery]:
        queries = [
            ResearchQuery(
                query_id=f"q_{uuid.uuid4().hex[:6]}",
                query_text=f"What is {topic}?",
                intent="define",
            ),
            ResearchQuery(
                query_id=f"q_{uuid.uuid4().hex[:6]}",
                query_text=f"Key facts about {topic}",
                intent="gather",
            ),
            ResearchQuery(
                query_id=f"q_{uuid.uuid4().hex[:6]}",
                query_text=f"Recent developments in {topic}",
                intent="explore",
            ),
        ]
        self._queries = queries
        return queries

    def _llm_generate_queries(self, topic: str) -> List[ResearchQuery]:
        prompt = (
            f"Generate research queries for the topic: {topic}\n"
            "Create 3-5 diverse queries to thoroughly research this topic.\n"
            'Respond with JSON array:\n'
            '[{"query": "<text>", "intent": "<define|gather|explore|verify>"}]'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            queries = []
            for item in parsed if isinstance(parsed, list) else []:
                queries.append(
                    ResearchQuery(
                        query_id=f"q_{uuid.uuid4().hex[:6]}",
                        query_text=item.get("query", topic),
                        intent=item.get("intent", "explore"),
                    )
                )
            self._queries = queries
            return queries
        except Exception as exc:
            logger.warning("LLM query generation failed: %s", exc)
            return self._heuristic_generate_queries(topic)

    def research(self, topic: str) -> ResearchReport:
        report_id = f"report_{uuid.uuid4().hex[:8]}"
        self._report = ResearchReport(report_id=report_id, topic=topic)

        queries = self.generate_queries(topic)
        self._report.queries = queries

        for iteration in range(self._max_iterations):
            logger.info("Research iteration %d/%d", iteration + 1, self._max_iterations)

            for query in queries:
                if query.status == "completed":
                    continue

                sources = self._retriever.retrieve(query.query_text, max_sources=3)
                for source in sources:
                    source = self._evaluator.evaluate(source, query.query_text, self._report.findings)
                    self._report.sources.append(source)

                    findings = self._extractor.extract(source, query.query_text, self._report.findings)
                    self._report.findings.extend(findings)
                    query.results.extend(findings)

                query.status = "completed"

            avg_conf = self._compute_avg_confidence()
            self._report.confidence_score = avg_conf
            if avg_conf >= self._confidence_threshold and len(self._report.sources) >= self._min_sources:
                break

            self._generate_followup_queries(topic)

        synthesis, confidence = self._synthesizer.synthesize(
            topic, self._report.findings, self._report.sources
        )
        self._report.synthesis = synthesis
        self._report.confidence_score = confidence

        return self._report

    def _compute_avg_confidence(self) -> float:
        if not self._report or not self._report.findings:
            return 0.0
        return sum(f.net_confidence for f in self._report.findings) / len(self._report.findings)

    def _generate_followup_queries(self, topic: str) -> None:
        contradicting = [f for f in self._report.findings if f.contradicting_sources]
        low_conf = [f for f in self._report.findings if f.net_confidence < 0.4]

        if contradicting and self._llm_fn:
            prompt = (
                f"Topic: {topic}\n"
                f"Contradicting findings found:\n"
                + "\n".join(f"- {f.claim[:100]}" for f in contradicting[:3])
                + "\n\nGenerate a follow-up query to resolve contradictions.\n"
                'Respond with JSON: {"query": "<text>", "intent": "verify"}'
            )
            try:
                raw = self._llm_fn(prompt)
                parsed = json.loads(raw)
                self._queries.append(
                    ResearchQuery(
                        query_id=f"q_{uuid.uuid4().hex[:6]}",
                        query_text=parsed.get("query", f"Verify {topic}"),
                        intent="verify",
                    )
                )
            except Exception:
                pass

    def format_report(self) -> str:
        if self._report is None:
            return "No research report available."
        lines = [
            f"=== Research Report: {self._report.topic} ===",
            f"Sources: {self._report.total_sources}",
            f"Findings: {len(self._report.findings)}",
            f"Confidence: {self._report.confidence_score:.2%}",
            "",
            "=== Synthesis ===",
            self._report.synthesis,
            "",
            f"=== Key Findings ({len(self._report.high_confidence_findings)} high-confidence) ===",
        ]
        for f in self._report.high_confidence_findings[:10]:
            lines.append(f"  [{f.net_confidence:.2f}] {f.claim}")
        return "\n".join(lines)

    def __repr__(self) -> str:
        if self._report:
            return f"ResearchPattern(topic={self._report.topic!r}, sources={self._report.total_sources})"
        return "ResearchPattern(no report)"
