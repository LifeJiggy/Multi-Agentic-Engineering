"""Code review loop pattern for the Multi-Agent Engineering System.

Provides a reusable code review loop template that orchestrates
iterative code analysis with file selection, review, issue extraction,
feedback generation, and refinement cycles.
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


class ReviewSeverity(Enum):
    """Severity of review findings."""
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


class ReviewCategory(Enum):
    """Categories of review findings."""
    BUG = "bug"
    SECURITY = "security"
    PERFORMANCE = "performance"
    STYLE = "style"
    ARCHITECTURE = "architecture"
    TEST_COVERAGE = "test_coverage"
    DOCUMENTATION = "documentation"
    ERROR_HANDLING = "error_handling"
    BEST_PRACTICE = "best_practice"


class ReviewPhase(Enum):
    """Phases of the review loop."""
    SCAN = "scan"
    FOCUS = "focus"
    REVIEW = "review"
    EXTRACT = "extract"
    PRIORITIZE = "prioritize"
    SUGGEST = "suggest"
    VERIFY = "verify"
    REPORT = "report"


@dataclass
class ReviewIssue:
    """A single issue found during code review."""
    issue_id: str = ""
    file_path: str = ""
    line_number: int = 0
    line_end: int = 0
    severity: ReviewSeverity = ReviewSeverity.INFO
    category: ReviewCategory = ReviewCategory.BEST_PRACTICE
    title: str = ""
    description: str = ""
    suggestion: str = ""
    code_snippet: str = ""
    confidence: float = 0.0
    verified: bool = False
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "issue_id": self.issue_id,
            "file_path": self.file_path,
            "line_range": f"{self.line_number}-{self.line_end}" if self.line_end else str(self.line_number),
            "severity": self.severity.value,
            "category": self.category.value,
            "title": self.title,
            "description": self.description,
            "suggestion": self.suggestion,
            "confidence": self.confidence,
            "verified": self.verified,
        }


@dataclass
class FileReview:
    """Review result for a single file."""
    file_path: str = ""
    content: str = ""
    language: str = ""
    issues: List[ReviewIssue] = field(default_factory=list)
    review_score: float = 0.0
    lines_reviewed: int = 0
    review_time_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_path": self.file_path,
            "language": self.language,
            "issue_count": len(self.issues),
            "review_score": round(self.review_score, 2),
            "lines_reviewed": self.lines_reviewed,
        }


@dataclass
class ReviewState:
    """Complete state of the code review loop."""
    target: str = ""
    phase: ReviewPhase = ReviewPhase.SCAN
    iteration: int = 0
    files_to_review: List[str] = field(default_factory=list)
    files_reviewed: List[str] = field(default_factory=list)
    file_reviews: List[FileReview] = field(default_factory=list)
    all_issues: List[ReviewIssue] = field(default_factory=list)
    focus_areas: List[str] = field(default_factory=list)
    review_context: str = ""
    summary: str = ""
    overall_score: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "target": self.target,
            "phase": self.phase.value,
            "iteration": self.iteration,
            "files_total": len(self.files_to_review),
            "files_reviewed": len(self.files_reviewed),
            "total_issues": len(self.all_issues),
            "overall_score": round(self.overall_score, 2),
        }


@dataclass
class ReviewConfig:
    """Configuration for the code review loop."""
    max_iterations: int = 5
    max_files_per_iteration: int = 10
    max_lines_per_review: int = 500
    review_depth: str = "thorough"
    focus_severity: Optional[ReviewSeverity] = ReviewSeverity.MEDIUM
    exclude_patterns: List[str] = field(default_factory=lambda: [
        "node_modules", "__pycache__", ".git", "dist", "build", "vendor"
    ])
    include_extensions: List[str] = field(default_factory=lambda: [
        ".py", ".js", ".ts", ".java", ".go", ".rs", ".rb", ".cpp", ".c", ".h"
    ])
    timeout_seconds: float = 600.0
    generate_suggestions: bool = True
    auto_fix: bool = False


class CodeReviewLoop:
    """Code review loop pattern for iterative code analysis.

    Orchestrates code review through phases: scan (find files),
    focus (select review targets), review (analyze code), extract
    (identify issues), prioritize (rank issues), suggest (generate fixes),
    verify (validate issues), and report (compile results).

    Usage::

        review = CodeReviewLoop(config=ReviewConfig(max_iterations=3))
        result = await review.run("/path/to/codebase")
    """

    def __init__(
        self,
        config: Optional[ReviewConfig] = None,
        scanner_fn: Optional[Callable[..., Any]] = None,
        reviewer_fn: Optional[Callable[..., Any]] = None,
        issue_extractor_fn: Optional[Callable[..., Any]] = None,
        suggestion_fn: Optional[Callable[..., Any]] = None,
        verifier_fn: Optional[Callable[..., Any]] = None,
    ) -> None:
        self._config = config or ReviewConfig()
        self._scanner_fn = scanner_fn
        self._reviewer_fn = reviewer_fn
        self._issue_extractor_fn = issue_extractor_fn
        self._suggestion_fn = suggestion_fn
        self._verifier_fn = verifier_fn
        self._state = ReviewState()
        self._start_time: Optional[float] = None
        self._callbacks: List[Callable[[str, ReviewState], None]] = []

    @property
    def state(self) -> ReviewState:
        return self._state

    def on_event(self, callback: Callable[[str, ReviewState], None]) -> None:
        self._callbacks.append(callback)

    def _notify(self, event: str) -> None:
        for cb in self._callbacks:
            try:
                cb(event, self._state)
            except Exception as e:
                logger.error("Callback error: %s", e)

    def _elapsed(self) -> float:
        return time.time() - self._start_time if self._start_time else 0.0

    def _check_timeout(self) -> bool:
        return self._elapsed() >= self._config.timeout_seconds

    def _should_include(self, file_path: str) -> bool:
        for pattern in self._config.exclude_patterns:
            if pattern in file_path:
                return False
        if self._config.include_extensions:
            return any(file_path.endswith(ext) for ext in self._config.include_extensions)
        return True

    def _calculate_overall_score(self) -> float:
        if not self._state.all_issues:
            return 10.0
        severity_weights = {
            ReviewSeverity.CRITICAL: 10.0,
            ReviewSeverity.HIGH: 5.0,
            ReviewSeverity.MEDIUM: 2.0,
            ReviewSeverity.LOW: 0.5,
            ReviewSeverity.INFO: 0.1,
        }
        total_penalty = sum(
            severity_weights.get(issue.severity, 0.1)
            for issue in self._state.all_issues
        )
        files_reviewed = max(len(self._state.files_reviewed), 1)
        penalty_per_file = total_penalty / files_reviewed
        score = max(0.0, 10.0 - penalty_per_file)
        return round(score, 2)

    async def _transition(self, phase: ReviewPhase) -> None:
        old = self._state.phase
        self._state.phase = phase
        logger.info("Review phase: %s -> %s", old.value, phase.value)
        self._notify(f"phase_{phase.value}")

    async def _phase_scan(self) -> None:
        """Scan phase: discover files to review."""
        await self._transition(ReviewPhase.SCAN)
        if self._scanner_fn:
            try:
                result = await self._scanner_fn(
                    target=self._state.target,
                    exclude=self._config.exclude_patterns,
                    extensions=self._config.include_extensions,
                )
                if isinstance(result, list):
                    self._state.files_to_review = [
                        f for f in result if self._should_include(f)
                    ]
            except Exception as e:
                logger.error("Scanner error: %s", e)
        logger.info("Scan complete: %d files found", len(self._state.files_to_review))

    async def _phase_focus(self) -> None:
        """Focus phase: select files for this iteration."""
        await self._transition(ReviewPhase.FOCUS)
        remaining = [
            f for f in self._state.files_to_review
            if f not in self._state.files_reviewed
        ]
        self._focus_areas = remaining[:self._config.max_files_per_iteration]
        logger.info("Focus: %d files selected for review", len(self._focus_areas))

    async def _phase_review(self) -> None:
        """Review phase: analyze selected files."""
        await self._transition(ReviewPhase.REVIEW)
        if not self._reviewer_fn:
            logger.warning("No reviewer function provided")
            return
        for file_path in self._focus_areas:
            if self._check_timeout():
                logger.warning("Review timed out")
                break
            start = time.time()
            try:
                result = await self._reviewer_fn(
                    file_path=file_path,
                    context=self._state.review_context,
                    focus=self._state.focus_areas,
                )
                elapsed_ms = (time.time() - start) * 1000
                if isinstance(result, dict):
                    review = FileReview(
                        file_path=file_path,
                        content=result.get("content", ""),
                        language=result.get("language", ""),
                        lines_reviewed=result.get("lines_reviewed", 0),
                        review_time_ms=elapsed_ms,
                    )
                    self._state.file_reviews.append(review)
                    self._state.files_reviewed.append(file_path)
                elif isinstance(result, FileReview):
                    result.review_time_ms = elapsed_ms
                    self._state.file_reviews.append(result)
                    self._state.files_reviewed.append(file_path)
            except Exception as e:
                logger.error("Review error for %s: %s", file_path, e)
        logger.info("Reviewed %d files", len(self._focus_areas))

    async def _phase_extract(self) -> None:
        """Extract phase: identify issues from reviews."""
        await self._transition(ReviewPhase.EXTRACT)
        if self._issue_extractor_fn:
            for review in self._state.file_reviews:
                if review.file_path in self._focus_areas:
                    try:
                        result = await self._issue_extractor_fn(
                            file_path=review.file_path,
                            content=review.content,
                            language=review.language,
                        )
                        if isinstance(result, list):
                            for item in result:
                                issue = ReviewIssue(
                                    file_path=review.file_path,
                                    line_number=item.get("line", 0),
                                    line_end=item.get("line_end", 0),
                                    severity=ReviewSeverity(item.get("severity", "info")),
                                    category=ReviewCategory(item.get("category", "best_practice")),
                                    title=item.get("title", ""),
                                    description=item.get("description", ""),
                                    suggestion=item.get("suggestion", ""),
                                    code_snippet=item.get("code", ""),
                                    confidence=item.get("confidence", 0.5),
                                )
                                self._state.all_issues.append(issue)
                    except Exception as e:
                        logger.error("Issue extraction error: %s", e)
        logger.info("Extracted %d issues total", len(self._state.all_issues))

    async def _phase_prioritize(self) -> None:
        """Prioritize phase: rank issues by severity and impact."""
        await self._transition(ReviewPhase.PRIORITIZE)
        severity_order = {
            ReviewSeverity.CRITICAL: 0,
            ReviewSeverity.HIGH: 1,
            ReviewSeverity.MEDIUM: 2,
            ReviewSeverity.LOW: 3,
            ReviewSeverity.INFO: 4,
        }
        self._state.all_issues.sort(
            key=lambda i: (severity_order.get(i.severity, 5), -i.confidence)
        )
        if self._config.focus_severity:
            threshold = severity_order.get(self._config.focus_severity, 5)
            self._state.focus_areas = [
                i.file_path for i in self._state.all_issues
                if severity_order.get(i.severity, 5) <= threshold
            ]
        self._state.overall_score = self._calculate_overall_score()
        logger.info("Prioritized: score=%.2f, focus_files=%d",
                     self._state.overall_score, len(self._state.focus_areas))

    async def _phase_suggest(self) -> None:
        """Suggest phase: generate fix suggestions."""
        await self._transition(ReviewPhase.SUGGEST)
        if not self._config.generate_suggestions or not self._suggestion_fn:
            return
        critical_issues = [
            i for i in self._state.all_issues
            if i.severity in (ReviewSeverity.CRITICAL, ReviewSeverity.HIGH)
        ]
        for issue in critical_issues[:10]:
            try:
                result = await self._suggestion_fn(
                    file_path=issue.file_path,
                    issue=issue.to_dict(),
                    code=issue.code_snippet,
                )
                if isinstance(result, dict):
                    issue.suggestion = result.get("suggestion", "")
                elif isinstance(result, str):
                    issue.suggestion = result
            except Exception as e:
                logger.warning("Suggestion error: %s", e)
        logger.info("Generated suggestions for %d critical/high issues", len(critical_issues))

    async def _phase_verify(self) -> None:
        """Verify phase: validate identified issues."""
        await self._transition(ReviewPhase.VERIFY)
        if not self._verifier_fn:
            for issue in self._state.all_issues:
                issue.verified = True
            return
        for issue in self._state.all_issues:
            try:
                result = await self._verifier_fn(
                    file_path=issue.file_path,
                    issue=issue.to_dict(),
                )
                if isinstance(result, dict):
                    issue.verified = result.get("verified", False)
                    if result.get("confidence") is not None:
                        issue.confidence = result["confidence"]
            except Exception as e:
                logger.warning("Verification error: %s", e)

    async def _phase_report(self) -> None:
        """Report phase: compile final review report."""
        await self._transition(ReviewPhase.REPORT)
        report_lines = [
            f"# Code Review Report",
            f"**Target**: {self._state.target}",
            f"**Overall Score**: {self._state.overall_score}/10.0",
            f"**Files Reviewed**: {len(self._state.files_reviewed)}/{len(self._state.files_to_review)}",
            f"**Total Issues**: {len(self._state.all_issues)}",
            "",
        ]
        severity_counts: Dict[str, int] = {}
        for issue in self._state.all_issues:
            key = issue.severity.value
            severity_counts[key] = severity_counts.get(key, 0) + 1
        report_lines.append("## Issue Summary")
        for sev in ["critical", "high", "medium", "low", "info"]:
            count = severity_counts.get(sev, 0)
            if count > 0:
                report_lines.append(f"- **{sev.upper()}**: {count}")
        report_lines.append("")
        report_lines.append("## Critical & High Issues")
        for issue in self._state.all_issues:
            if issue.severity in (ReviewSeverity.CRITICAL, ReviewSeverity.HIGH):
                report_lines.append(f"### [{issue.severity.value.upper()}] {issue.title}")
                report_lines.append(f"**File**: `{issue.file_path}:{issue.line_number}`")
                report_lines.append(f"**Category**: {issue.category.value}")
                report_lines.append(f"{issue.description}")
                if issue.suggestion:
                    report_lines.append(f"**Suggestion**: {issue.suggestion}")
                report_lines.append("")
        self._state.summary = "\n".join(report_lines)
        logger.info("Report generated: %d lines", len(self._state.summary.split("\n")))

    async def run(self, target: str) -> ReviewState:
        """Run the full code review loop.

        Args:
            target: Path or URL to the codebase to review.

        Returns:
            ReviewState with all review results.
        """
        self._state = ReviewState(target=target)
        self._start_time = time.time()
        logger.info("Code review started: %s", target)

        await self._phase_scan()

        while self._state.iteration < self._config.max_iterations:
            if self._check_timeout():
                logger.warning("Review timed out after %.0fs", self._elapsed())
                break
            remaining = [
                f for f in self._state.files_to_review
                if f not in self._state.files_reviewed
            ]
            if not remaining:
                break
            self._state.iteration += 1
            await self._phase_focus()
            await self._phase_review()
            await self._phase_extract()

        await self._phase_prioritize()
        await self._phase_suggest()
        await self._phase_verify()
        await self._phase_report()

        logger.info("Code review complete: %d issues found, score=%.2f",
                     len(self._state.all_issues), self._state.overall_score)
        return self._state

    def get_summary(self) -> Dict[str, Any]:
        summary = self._state.to_dict()
        summary["elapsed_seconds"] = round(self._elapsed(), 2)
        summary["severity_breakdown"] = {}
        for issue in self._state.all_issues:
            key = issue.severity.value
            summary["severity_breakdown"][key] = summary["severity_breakdown"].get(key, 0) + 1
        return summary
