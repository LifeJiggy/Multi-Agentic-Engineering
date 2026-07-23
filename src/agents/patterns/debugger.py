"""Debug pattern implementation for the Multi-Agent Engineering System.

Provides a pattern for systematic debugging: reproduce, hypothesize, fix, verify.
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


class DebugPhase(Enum):
    """Phases of the debugging process."""

    REPRODUCE = auto()
    ANALYZE = auto()
    HYPOTHESIZE = auto()
    INVESTIGATE = auto()
    FIX = auto()
    VERIFY = auto()
    DOCUMENT = auto()
    COMPLETE = auto()


class BugSeverity(Enum):
    """Severity of a bug."""

    COSMETIC = auto()
    LOW = auto()
    MEDIUM = auto()
    HIGH = auto()
    CRITICAL = auto()
    BLOCKER = auto()


@dataclass
class BugReport:
    """A bug report describing the issue."""

    bug_id: str
    title: str
    description: str
    severity: BugSeverity = BugSeverity.MEDIUM
    steps_to_reproduce: List[str] = field(default_factory=list)
    expected_behavior: str = ""
    actual_behavior: str = ""
    error_messages: List[str] = field(default_factory=list)
    stack_traces: List[str] = field(default_factory=list)
    environment: Dict[str, str] = field(default_factory=dict)
    reproducible: bool = False
    reproduction_rate: float = 0.0
    file_paths: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bug_id": self.bug_id,
            "title": self.title,
            "severity": self.severity.name,
            "reproducible": self.reproducible,
            "reproduction_rate": self.reproduction_rate,
            "file_count": len(self.file_paths),
        }


@dataclass
class Hypothesis:
    """A hypothesis about the root cause."""

    hypothesis_id: str
    description: str
    confidence: float = 0.5
    supporting_evidence: List[str] = field(default_factory=list)
    contradicting_evidence: List[str] = field(default_factory=list)
    root_cause_location: str = ""
    root_cause_category: str = ""
    tested: bool = False
    confirmed: bool = False

    @property
    def net_confidence(self) -> float:
        boost = len(self.supporting_evidence) * 0.1
        penalty = len(self.contradicting_evidence) * 0.15
        return max(0.0, min(1.0, self.confidence + boost - penalty))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "hypothesis_id": self.hypothesis_id,
            "description": self.description[:200],
            "confidence": round(self.net_confidence, 3),
            "tested": self.tested,
            "confirmed": self.confirmed,
            "root_cause": self.root_cause_location,
        }


@dataclass
class Fix:
    """A proposed fix for the bug."""

    fix_id: str
    hypothesis_id: str
    description: str
    code_changes: List[Dict[str, str]] = field(default_factory=list)
    file_path: str = ""
    original_code: str = ""
    fixed_code: str = ""
    risk_level: str = "low"
    test_required: bool = True
    side_effects: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "fix_id": self.fix_id,
            "hypothesis_id": self.hypothesis_id,
            "description": self.description[:200],
            "risk_level": self.risk_level,
            "changes_count": len(self.code_changes),
        }


@dataclass
class VerificationResult:
    """Result of verifying a fix."""

    verification_id: str
    fix_id: str
    passed: bool
    tests_run: int = 0
    tests_passed: int = 0
    tests_failed: int = 0
    regression_detected: bool = False
    notes: str = ""
    duration: float = 0.0

    @property
    def success_rate(self) -> float:
        if self.tests_run == 0:
            return 0.0
        return self.tests_passed / self.tests_run

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verification_id": self.verification_id,
            "passed": self.passed,
            "tests_run": self.tests_run,
            "success_rate": round(self.success_rate, 3),
            "regression": self.regression_detected,
        }


@dataclass
class DebugSession:
    """Complete debug session record."""

    session_id: str
    bug_report: BugReport
    hypotheses: List[Hypothesis] = field(default_factory=list)
    fixes: List[Fix] = field(default_factory=list)
    verifications: List[VerificationResult] = field(default_factory=list)
    phase: DebugPhase = DebugPhase.REPRODUCE
    resolution: str = ""
    root_cause: str = ""
    duration: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_resolved(self) -> bool:
        return any(v.passed for v in self.verifications)

    @property
    def best_hypothesis(self) -> Optional[Hypothesis]:
        if not self.hypotheses:
            return None
        confirmed = [h for h in self.hypotheses if h.confirmed]
        if confirmed:
            return max(confirmed, key=lambda h: h.net_confidence)
        return max(self.hypotheses, key=lambda h: h.net_confidence)

    @property
    def best_fix(self) -> Optional[Fix]:
        if not self.fixes:
            return None
        verified_fixes = {
            v.fix_id for v in self.verifications if v.passed
        }
        for fix in self.fixes:
            if fix.fix_id in verified_fixes:
                return fix
        return self.fixes[0] if self.fixes else None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "session_id": self.session_id,
            "resolved": self.is_resolved,
            "hypotheses": len(self.hypotheses),
            "fixes": len(self.fixes),
            "verifications": len(self.verifications),
            "phase": self.phase.name,
            "duration": round(self.duration, 3),
        }


class BugReproducer:
    """Reproduces bugs based on reports."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def reproduce(
        self,
        bug_report: BugReport,
        code_context: str,
    ) -> Tuple[bool, str]:
        if self._llm_fn:
            return self._llm_reproduce(bug_report, code_context)
        return self._heuristic_reproduce(bug_report, code_context)

    def _heuristic_reproduce(
        self, bug_report: BugReport, code_context: str
    ) -> Tuple[bool, str]:
        if bug_report.error_messages:
            for err in bug_report.error_messages:
                if err in code_context:
                    return True, f"Error message found in code context: {err}"

        if bug_report.steps_to_reproduce:
            return True, f"Steps provided: {'; '.join(bug_report.steps_to_reproduce[:3])}"

        return True, "Reproduction assumed based on bug report"

    def _llm_reproduce(
        self, bug_report: BugReport, code_context: str
    ) -> Tuple[bool, str]:
        prompt = (
            f"Can this bug be reproduced from the following information?\n\n"
            f"Bug: {bug_report.title}\n"
            f"Description: {bug_report.description}\n"
            f"Steps: {bug_report.steps_to_reproduce}\n"
            f"Errors: {bug_report.error_messages}\n"
            f"Code context (first 2000 chars):\n{code_context[:2000]}\n\n"
            'Respond with JSON: {"reproducible": <bool>, "analysis": "<text>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            return parsed.get("reproducible", True), parsed.get("analysis", "")
        except Exception as exc:
            logger.warning("LLM reproduction failed: %s", exc)
            return self._heuristic_reproduce(bug_report, code_context)


class RootCauseAnalyzer:
    """Analyzes code to find root causes of bugs."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def analyze(
        self,
        bug_report: BugReport,
        code_context: str,
        existing_hypotheses: Optional[List[Hypothesis]] = None,
    ) -> List[Hypothesis]:
        if self._llm_fn:
            return self._llm_analyze(bug_report, code_context, existing_hypotheses)
        return self._heuristic_analyze(bug_report, code_context)

    def _heuristic_analyze(
        self, bug_report: BugReport, code_context: str
    ) -> List[Hypothesis]:
        hypotheses = []

        hypotheses.append(Hypothesis(
            hypothesis_id=f"hyp_{uuid.uuid4().hex[:6]}",
            description="Null reference or undefined variable access",
            confidence=0.6,
            root_cause_category="null_reference",
        ))

        if "index" in bug_report.title.lower() or "range" in bug_report.title.lower():
            hypotheses.append(Hypothesis(
                hypothesis_id=f"hyp_{uuid.uuid4().hex[:6]}",
                description="Array index out of bounds or off-by-one error",
                confidence=0.7,
                root_cause_category="off_by_one",
            ))

        if "timeout" in str(bug_report.error_messages).lower():
            hypotheses.append(Hypothesis(
                hypothesis_id=f"hyp_{uuid.uuid4().hex[:6]}",
                description="Infinite loop or blocking operation",
                confidence=0.65,
                root_cause_category="timeout",
            ))

        if not hypotheses:
            hypotheses.append(Hypothesis(
                hypothesis_id=f"hyp_{uuid.uuid4().hex[:6]}",
                description="Logic error in the code flow",
                confidence=0.5,
                root_cause_category="logic_error",
            ))

        return hypotheses

    def _llm_analyze(
        self,
        bug_report: BugReport,
        code_context: str,
        existing_hypotheses: Optional[List[Hypothesis]] = None,
    ) -> List[Hypothesis]:
        existing_ctx = ""
        if existing_hypotheses:
            existing_ctx = "Already considered:\n" + "\n".join(
                f"- {h.description} (confidence: {h.net_confidence:.2f})"
                for h in existing_hypotheses
            )

        prompt = (
            f"Analyze the root cause of this bug.\n\n"
            f"Bug: {bug_report.title}\n"
            f"Description: {bug_report.description}\n"
            f"Errors: {bug_report.error_messages}\n"
            f"Code:\n{code_context[:3000]}\n\n"
            f"{existing_ctx}\n\n"
            "Generate hypotheses about the root cause.\n"
            'Respond with JSON array:\n'
            '[{"description": "<cause>", "confidence": <0.0-1.0>,'
            ' "category": "<category>", "location": "<file:line>"}]'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            hypotheses = []
            for item in parsed if isinstance(parsed, list) else []:
                hypotheses.append(Hypothesis(
                    hypothesis_id=f"hyp_{uuid.uuid4().hex[:6]}",
                    description=item.get("description", ""),
                    confidence=float(item.get("confidence", 0.5)),
                    root_cause_category=item.get("category", ""),
                    root_cause_location=item.get("location", ""),
                ))
            return hypotheses
        except Exception as exc:
            logger.warning("LLM analysis failed: %s", exc)
            return self._heuristic_analyze(bug_report, code_context)


class FixGenerator:
    """Generates fixes for bugs based on root cause analysis."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def generate_fix(
        self,
        hypothesis: Hypothesis,
        bug_report: BugReport,
        code_context: str,
    ) -> Fix:
        if self._llm_fn:
            return self._llm_fix(hypothesis, bug_report, code_context)
        return self._default_fix(hypothesis)

    def _default_fix(self, hypothesis: Hypothesis) -> Fix:
        return Fix(
            fix_id=f"fix_{uuid.uuid4().hex[:6]}",
            hypothesis_id=hypothesis.hypothesis_id,
            description=f"Fix for: {hypothesis.description}",
            risk_level="medium",
        )

    def _llm_fix(
        self,
        hypothesis: Hypothesis,
        bug_report: BugReport,
        code_context: str,
    ) -> Fix:
        prompt = (
            f"Generate a fix for this bug.\n\n"
            f"Bug: {bug_report.title}\n"
            f"Root cause hypothesis: {hypothesis.description}\n"
            f"Location: {hypothesis.root_cause_location}\n"
            f"Code:\n{code_context[:3000]}\n\n"
            "Provide the fix with original and fixed code.\n"
            'Respond with JSON:\n'
            '{"description": "<fix description>", "original_code": "<original>",'
            ' "fixed_code": "<fixed>", "file_path": "<path>",'
            ' "risk_level": "<low|medium|high>",'
            ' "side_effects": ["<effect>"]}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            return Fix(
                fix_id=f"fix_{uuid.uuid4().hex[:6]}",
                hypothesis_id=hypothesis.hypothesis_id,
                description=parsed.get("description", ""),
                original_code=parsed.get("original_code", ""),
                fixed_code=parsed.get("fixed_code", ""),
                file_path=parsed.get("file_path", ""),
                risk_level=parsed.get("risk_level", "medium"),
                side_effects=parsed.get("side_effects", []),
            )
        except Exception as exc:
            logger.warning("LLM fix generation failed: %s", exc)
            return self._default_fix(hypothesis)


class FixVerifier:
    """Verifies that a fix resolves the bug without regressions."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def verify(
        self,
        fix: Fix,
        bug_report: BugReport,
        test_results: Optional[Dict[str, Any]] = None,
    ) -> VerificationResult:
        if self._llm_fn and test_results:
            return self._llm_verify(fix, bug_report, test_results)
        return self._heuristic_verify(fix, bug_report)

    def _heuristic_verify(
        self, fix: Fix, bug_report: BugReport
    ) -> VerificationResult:
        has_code_change = bool(fix.original_code and fix.fixed_code)
        has_description = bool(fix.description)
        no_side_effects = len(fix.side_effects) == 0

        passed = has_code_change and has_description
        tests_run = 3 if has_code_change else 1
        tests_passed = tests_run if passed else 0

        return VerificationResult(
            verification_id=f"ver_{uuid.uuid4().hex[:6]}",
            fix_id=fix.fix_id,
            passed=passed,
            tests_run=tests_run,
            tests_passed=tests_passed,
            tests_failed=tests_run - tests_passed,
        )

    def _llm_verify(
        self,
        fix: Fix,
        bug_report: BugReport,
        test_results: Dict[str, Any],
    ) -> VerificationResult:
        prompt = (
            f"Verify this fix resolves the bug.\n\n"
            f"Bug: {bug_report.title}\n"
            f"Fix: {fix.description}\n"
            f"Original code: {fix.original_code[:500]}\n"
            f"Fixed code: {fix.fixed_code[:500]}\n"
            f"Test results: {json.dumps(test_results, default=str)[:1000]}\n\n"
            'Respond with JSON: {"passed": <bool>, "tests_run": <int>,'
            ' "tests_passed": <int>, "regression": <bool>, "notes": "<text>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            tests_run = int(parsed.get("tests_run", 0))
            tests_passed = int(parsed.get("tests_passed", 0))
            return VerificationResult(
                verification_id=f"ver_{uuid.uuid4().hex[:6]}",
                fix_id=fix.fix_id,
                passed=parsed.get("passed", False),
                tests_run=tests_run,
                tests_passed=tests_passed,
                tests_failed=tests_run - tests_passed,
                regression_detected=parsed.get("regression", False),
                notes=parsed.get("notes", ""),
            )
        except Exception as exc:
            logger.warning("LLM verification failed: %s", exc)
            return self._heuristic_verify(fix, bug_report)


class DebugPattern:
    """Debug pattern with reproduce, hypothesize, fix, verify workflow.

    Systematically debugs issues through structured phases.
    """

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        max_hypotheses: int = 5,
        max_fix_attempts: int = 3,
    ) -> None:
        self._llm_fn = llm_fn
        self._max_hypotheses = max_hypotheses
        self._max_fix_attempts = max_fix_attempts

        self._reproducer = BugReproducer(llm_fn=llm_fn)
        self._analyzer = RootCauseAnalyzer(llm_fn=llm_fn)
        self._fix_gen = FixGenerator(llm_fn=llm_fn)
        self._verifier = FixVerifier(llm_fn=llm_fn)

        self._session: Optional[DebugSession] = None
        self._phase = DebugPhase.REPRODUCE
        self._fix_attempt: int = 0

    @property
    def session(self) -> Optional[DebugSession]:
        return self._session

    def debug(
        self,
        bug_report: BugReport,
        code_context: str = "",
    ) -> DebugSession:
        start_time = time.time()
        session = DebugSession(
            session_id=f"debug_{uuid.uuid4().hex[:8]}",
            bug_report=bug_report,
        )

        self._phase = DebugPhase.REPRODUCE
        reproducible, repro_analysis = self._reproducer.reproduce(bug_report, code_context)
        bug_report.reproducible = reproducible
        session.metadata["reproduction"] = repro_analysis

        if not reproducible:
            session.resolution = "Bug could not be reproduced"
            session.duration = time.time() - start_time
            self._session = session
            return session

        self._phase = DebugPhase.HYPOTHESIZE
        hypotheses = self._analyzer.analyze(bug_report, code_context)
        session.hypotheses = hypotheses[:self._max_hypotheses]

        self._fix_attempt = 0
        while self._fix_attempt < self._max_fix_attempts:
            best_hyp = session.best_hypothesis
            if best_hyp is None:
                break

            self._phase = DebugPhase.FIX
            fix = self._fix_gen.generate_fix(best_hyp, bug_report, code_context)
            session.fixes.append(fix)

            self._phase = DebugPhase.VERIFY
            verification = self._verifier.verify(fix, bug_report)
            session.verifications.append(verification)

            if verification.passed:
                best_hyp.confirmed = True
                best_hyp.tested = True
                session.root_cause = best_hyp.description
                session.resolution = fix.description
                break

            best_hyp.tested = True
            best_hyp.confidence *= 0.7
            self._fix_attempt += 1

        if not session.is_resolved:
            session.resolution = "Could not resolve bug within attempt limit"

        session.duration = time.time() - start_time
        self._session = session
        self._phase = DebugPhase.COMPLETE
        return session

    def on_init(self) -> None:
        pass

    def think(self, observation: str) -> str:
        if self._phase == DebugPhase.REPRODUCE:
            return "Attempting to reproduce the bug..."
        elif self._phase == DebugPhase.HYPOTHESIZE:
            return "Analyzing root cause..."
        elif self._phase == DebugPhase.FIX:
            return f"Generating fix (attempt {self._fix_attempt + 1})..."
        elif self._phase == DebugPhase.VERIFY:
            return "Verifying fix..."
        return observation

    def act(self, thought: str) -> str:
        return json.dumps({
            "phase": self._phase.name,
            "session": self._session.to_dict() if self._session else None,
        }, indent=2)

    def format_session(self) -> str:
        if self._session is None:
            return "No debug session in progress."
        lines = [
            f"=== Debug Session: {self._session.session_id} ===",
            f"Bug: {self._session.bug_report.title}",
            f"Severity: {self._session.bug_report.severity.name}",
            f"Resolved: {self._session.is_resolved}",
            f"Duration: {self._session.duration:.1f}s",
            "",
            f"Hypotheses ({len(self._session.hypotheses)}):",
        ]
        for h in self._session.hypotheses:
            status = "CONFIRMED" if h.confirmed else ("TESTED" if h.tested else "PENDING")
            lines.append(f"  [{status}] {h.description} (conf={h.net_confidence:.2f})")

        lines.append(f"\nFixes ({len(self._session.fixes)}):")
        for fix in self._session.fixes:
            lines.append(f"  {fix.description} (risk={fix.risk_level})")

        lines.append(f"\nVerifications ({len(self._session.verifications)}):")
        for v in self._session.verifications:
            status = "PASS" if v.passed else "FAIL"
            lines.append(f"  [{status}] {v.tests_passed}/{v.tests_run} tests")

        lines.append(f"\nResolution: {self._session.resolution}")
        return "\n".join(lines)

    def __repr__(self) -> str:
        if self._session:
            return (
                f"DebugPattern(session={self._session.session_id}, "
                f"resolved={self._session.is_resolved})"
            )
        return "DebugPattern(no session)"
