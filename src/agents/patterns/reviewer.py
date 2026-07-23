"""Code review pattern implementation for the Multi-Agent Engineering System.

Provides a pattern for systematic code review, suggestion generation,
and quality assessment.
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


class IssueSeverity(Enum):
    """Severity levels for code issues."""

    INFO = auto()
    LOW = auto()
    MEDIUM = auto()
    HIGH = auto()
    CRITICAL = auto()


class IssueCategory(Enum):
    """Categories of code issues."""

    BUG = auto()
    SECURITY = auto()
    PERFORMANCE = auto()
    STYLE = auto()
    DOCUMENTATION = auto()
    TESTING = auto()
    ARCHITECTURE = auto()
    ERROR_HANDLING = auto()
    NAMING = auto()
    DUPLICATION = auto()


@dataclass
class CodeIssue:
    """A specific issue found in code."""

    issue_id: str
    category: IssueCategory
    severity: IssueSeverity
    file_path: str = ""
    line_number: int = 0
    column: int = 0
    message: str = ""
    suggestion: str = ""
    code_snippet: str = ""
    rule_id: str = ""
    auto_fixable: bool = False

    @property
    def priority_score(self) -> float:
        severity_weights = {
            IssueSeverity.CRITICAL: 1.0,
            IssueSeverity.HIGH: 0.8,
            IssueSeverity.MEDIUM: 0.5,
            IssueSeverity.LOW: 0.3,
            IssueSeverity.INFO: 0.1,
        }
        return severity_weights.get(self.severity, 0.5)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "issue_id": self.issue_id,
            "category": self.category.name,
            "severity": self.severity.name,
            "file_path": self.file_path,
            "priority_score": round(self.priority_score, 3),
        }

    @property
    def priority_score(self) -> float:
        return self.priority_score if hasattr(self, '_priority_score') else self.priority_score

    def __post_init__(self) -> None:
        self._priority_score = self.priority_score if hasattr(self, '_priority_score') else self.priority_score


@dataclass
class ReviewSuggestion:
    """A suggestion for code improvement."""

    suggestion_id: str
    issue_id: Optional[str] = None
    title: str = ""
    description: str = ""
    code_example: str = ""
    category: IssueCategory = IssueCategory.STYLE
    priority: int = 5
    auto_applicable: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "suggestion_id": self.suggestion_id,
            "title": self.title,
            "category": self.category.name,
            "priority": self.priority,
            "auto_applicable": self.auto_applicable,
        }


@dataclass
class ReviewMetrics:
    """Aggregate metrics from a code review."""

    total_files: int = 0
    total_lines: int = 0
    total_issues: int = 0
    issues_by_severity: Dict[str, int] = field(default_factory=dict)
    issues_by_category: Dict[str, int] = field(default_factory=dict)
    overall_score: float = 0.0
    maintainability_index: float = 0.0
    documentation_coverage: float = 0.0
    test_coverage_estimate: float = 0.0

    @property
    def critical_count(self) -> int:
        return self.issues_by_severity.get("CRITICAL", 0)

    @property
    def high_count(self) -> int:
        return self.issues_by_severity.get("HIGH", 0)

    @property
    def score_grade(self) -> str:
        if self.overall_score >= 0.9:
            return "A"
        elif self.overall_score >= 0.8:
            return "B"
        elif self.overall_score >= 0.7:
            return "C"
        elif self.overall_score >= 0.5:
            return "D"
        return "F"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_files": self.total_files,
            "total_lines": self.total_lines,
            "total_issues": self.total_issues,
            "overall_score": round(self.overall_score, 3),
            "grade": self.score_grade,
            "issues_by_severity": self.issues_by_severity,
            "issues_by_category": self.issues_by_category,
        }


@dataclass
class ReviewReport:
    """Complete code review report."""

    report_id: str
    code_files: List[Dict[str, str]] = field(default_factory=list)
    issues: List[CodeIssue] = field(default_factory=list)
    suggestions: List[ReviewSuggestion] = field(default_factory=list)
    metrics: ReviewMetrics = field(default_factory=ReviewMetrics)
    summary: str = ""
    approved: bool = False
    review_duration: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "report_id": self.report_id,
            "files_reviewed": len(self.code_files),
            "issues_found": len(self.issues),
            "suggestions": len(self.suggestions),
            "approved": self.approved,
            "metrics": self.metrics.to_dict(),
        }


class StaticAnalyzer:
    """Performs static analysis on code."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def analyze(self, code: str, filename: str) -> List[CodeIssue]:
        issues: List[CodeIssue] = []

        issues.extend(self._check_style(code, filename))
        issues.extend(self._check_patterns(code, filename))

        if self._llm_fn:
            issues.extend(self._llm_analyze(code, filename))

        return issues

    def _check_style(self, code: str, filename: str) -> List[CodeIssue]:
        issues = []
        lines = code.split("\n")

        for i, line in enumerate(lines, 1):
            if len(line) > 120:
                issues.append(CodeIssue(
                    issue_id=f"style_{uuid.uuid4().hex[:6]}",
                    category=IssueCategory.STYLE,
                    severity=IssueSeverity.LOW,
                    file_path=filename,
                ))
            if line.rstrip() != line and line.strip():
                issues.append(CodeIssue(
                    issue_id=f"trailing_{uuid.uuid4().hex[:6]}",
                    category=IssueCategory.STYLE,
                    severity=IssueSeverity.INFO,
                    file_path=filename,
                ))

        if code.count("\n\n\n") > 2:
            issues.append(CodeIssue(
                issue_id=f"blank_{uuid.uuid4().hex[:6]}",
                category=IssueCategory.STYLE,
                severity=IssueSeverity.INFO,
                file_path=filename,
            ))

        return issues

    def _check_patterns(self, code: str, filename: str) -> List[CodeIssue]:
        issues = []

        security_patterns = [
            (r"eval\(", "Use of eval() - potential security risk"),
            (r"exec\(", "Use of exec() - potential security risk"),
            (r"__import__", "Dynamic import - review for security"),
            (r"pickle\.loads", "Unsafe deserialization with pickle"),
            (r"shell=True", "Shell injection risk with subprocess"),
        ]
        for pattern, message in security_patterns:
            import re
            if re.search(pattern, code):
                issues.append(CodeIssue(
                    issue_id=f"sec_{uuid.uuid4().hex[:6]}",
                    category=IssueCategory.SECURITY,
                    severity=IssueSeverity.HIGH,
                    file_path=filename,
                ))

        if "except:" in code or "except Exception:" in code:
            issues.append(CodeIssue(
                issue_id=f"err_{uuid.uuid4().hex[:6]}",
                category=IssueCategory.ERROR_HANDLING,
                severity=IssueSeverity.MEDIUM,
                file_path=filename,
            ))

        if code.count("import ") > 15:
            issues.append(CodeIssue(
                issue_id=f"arch_{uuid.uuid4().hex[:6]}",
                category=IssueCategory.ARCHITECTURE,
                severity=IssueSeverity.LOW,
                file_path=filename,
            ))

        return issues

    def _llm_analyze(self, code: str, filename: str) -> List[CodeIssue]:
        prompt = (
            f"Analyze this code for bugs, security issues, and quality problems.\n"
            f"File: {filename}\n"
            f"Code:\n{code[:3000]}\n\n"
            "Respond with JSON array:\n"
            '[{"category": "<BUG|SECURITY|PERFORMANCE|STYLE|ERROR_HANDLING|ARCHITECTURE>",'
            ' "severity": "<INFO|LOW|MEDIUM|HIGH|CRITICAL>",'
            ' "description": "<issue description>"}]'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            issues = []
            for item in parsed if isinstance(parsed, list) else []:
                try:
                    cat = IssueCategory[item.get("category", "BUG").upper()]
                except KeyError:
                    cat = IssueCategory.BUG
                try:
                    sev = IssueSeverity[item.get("severity", "MEDIUM").upper()]
                except KeyError:
                    sev = IssueSeverity.MEDIUM
                issues.append(CodeIssue(
                    issue_id=f"llm_{uuid.uuid4().hex[:6]}",
                    category=cat,
                    severity=sev,
                    file_path=filename,
                ))
            return issues
        except Exception as exc:
            logger.warning("LLM analysis failed: %s", exc)
            return []


class SuggestionGenerator:
    """Generates improvement suggestions for code issues."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def generate(
        self,
        issues: List[CodeIssue],
        code: str,
        filename: str,
    ) -> List[ReviewSuggestion]:
        suggestions = []
        for issue in issues:
            suggestion = self._generate_for_issue(issue, code, filename)
            if suggestion:
                suggestions.append(suggestion)
        return suggestions

    def _generate_for_issue(
        self, issue: CodeIssue, code: str, filename: str
    ) -> Optional[ReviewSuggestion]:
        if self._llm_fn:
            return self._llm_suggestion(issue, code, filename)
        return self._default_suggestion(issue)

    def _default_suggestion(self, issue: CodeIssue) -> ReviewSuggestion:
        category_suggestions = {
            IssueCategory.BUG: "Review and fix the identified bug",
            IssueCategory.SECURITY: "Address the security vulnerability",
            IssueCategory.PERFORMANCE: "Optimize the performance issue",
            IssueCategory.STYLE: "Apply consistent code formatting",
            IssueCategory.DOCUMENTATION: "Add or improve documentation",
            IssueCategory.TESTING: "Add test coverage",
            IssueCategory.ARCHITECTURE: "Consider refactoring for better structure",
            IssueCategory.ERROR_HANDLING: "Improve error handling",
            IssueCategory.NAMING: "Use more descriptive names",
            IssueCategory.DUPLICATION: "Extract duplicated code",
        }
        title = category_suggestions.get(issue.category, "Review issue")
        priority = {
            IssueSeverity.CRITICAL: 10,
            IssueSeverity.HIGH: 8,
            IssueSeverity.MEDIUM: 5,
            IssueSeverity.LOW: 3,
            IssueSeverity.INFO: 1,
        }.get(issue.severity, 5)

        return ReviewSuggestion(
            suggestion_id=f"sug_{uuid.uuid4().hex[:6]}",
            issue_id=issue.issue_id,
            title=title,
            description=f"Address {issue.category.name.lower()} issue (severity: {issue.severity.name})",
            category=issue.category,
            priority=priority,
        )

    def _llm_suggestion(
        self, issue: CodeIssue, code: str, filename: str
    ) -> Optional[ReviewSuggestion]:
        prompt = (
            f"Suggest a fix for this code issue:\n"
            f"Category: {issue.category.name}\n"
            f"Severity: {issue.severity.name}\n"
            f"File: {filename}\n"
            f"Code (first 1000 chars): {code[:1000]}\n\n"
            'Respond with JSON: {"title": "<title>", "description": "<fix description>",'
            ' "code_example": "<fixed code snippet>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            priority = {IssueSeverity.CRITICAL: 10, IssueSeverity.HIGH: 8}.get(issue.severity, 5)
            return ReviewSuggestion(
                suggestion_id=f"sug_{uuid.uuid4().hex[:6]}",
                issue_id=issue.issue_id,
                title=parsed.get("title", ""),
                description=parsed.get("description", ""),
                code_example=parsed.get("code_example", ""),
                category=issue.category,
                priority=priority,
            )
        except Exception:
            return self._default_suggestion(issue)


class ReviewerPattern:
    """Code review pattern with systematic analysis and suggestion generation.

    Reviews code files, identifies issues, generates suggestions,
    and produces a comprehensive review report.
    """

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        quality_threshold: float = 0.7,
    ) -> None:
        self._llm_fn = llm_fn
        self._quality_threshold = quality_threshold
        self._analyzer = StaticAnalyzer(llm_fn=llm_fn)
        self._suggestion_gen = SuggestionGenerator(llm_fn=llm_fn)
        self._report: Optional[ReviewReport] = None

    @property
    def report(self) -> Optional[ReviewReport]:
        return self._report

    def review(self, code_files: List[Dict[str, str]]) -> ReviewReport:
        start_time = time.time()
        report = ReviewReport(report_id=f"rev_{uuid.uuid4().hex[:8]}")

        all_issues: List[CodeIssue] = []
        all_suggestions: List[ReviewSuggestion] = []
        total_lines = 0

        for file_data in code_files:
            code = file_data.get("content", "")
            filename = file_data.get("filename", "unknown")
            report.code_files.append({"filename": filename, "content": code[:500]})
            total_lines += code.count("\n") + 1

            issues = self._analyzer.analyze(code, filename)
            all_issues.extend(issues)

            suggestions = self._suggestion_gen.generate(issues, code, filename)
            all_suggestions.extend(suggestions)

        report.issues = all_issues
        report.suggestions = all_suggestions
        report.metrics = self._compute_metrics(code_files, all_issues, total_lines)
        report.review_duration = time.time() - start_time
        report.approved = (
            report.metrics.overall_score >= self._quality_threshold
            and report.metrics.critical_count == 0
        )

        self._report = report
        return report

    def _compute_metrics(
        self,
        code_files: List[Dict[str, str]],
        issues: List[CodeIssue],
        total_lines: int,
    ) -> ReviewMetrics:
        metrics = ReviewMetrics()
        metrics.total_files = len(code_files)
        metrics.total_lines = total_lines
        metrics.total_issues = len(issues)

        for issue in issues:
            sev_name = issue.severity.name
            metrics.issues_by_severity[sev_name] = metrics.issues_by_severity.get(sev_name, 0) + 1
            cat_name = issue.category.name
            metrics.issues_by_category[cat_name] = metrics.issues_by_category.get(cat_name, 0) + 1

        penalty = 0.0
        penalty += metrics.issues_by_severity.get("CRITICAL", 0) * 0.3
        penalty += metrics.issues_by_severity.get("HIGH", 0) * 0.15
        penalty += metrics.issues_by_severity.get("MEDIUM", 0) * 0.05
        penalty += metrics.issues_by_severity.get("LOW", 0) * 0.01

        lines_penalty = min(0.2, total_lines / 5000 * 0.1)
        metrics.overall_score = max(0.0, min(1.0, 1.0 - penalty - lines_penalty))

        doc_indicators = sum(1 for f in code_files if '"""' in f.get("content", "") or "'''" in f.get("content", ""))
        metrics.documentation_coverage = doc_indicators / max(1, len(code_files))

        test_indicators = sum(
            1 for f in code_files
            if "test" in f.get("filename", "").lower() or "assert" in f.get("content", "").lower()
        )
        metrics.test_coverage_estimate = test_indicators / max(1, len(code_files))

        metrics.maintainability_index = (
            metrics.overall_score * 0.5
            + (1 - penalty) * 0.3
            + metrics.documentation_coverage * 0.2
        )

        return metrics

    def format_report(self) -> str:
        if self._report is None:
            return "No review report available."
        lines = [
            f"=== Code Review Report: {self._report.report_id} ===",
            f"Files: {self._report.metrics.total_files}",
            f"Lines: {self._report.metrics.total_lines}",
            f"Score: {self._report.metrics.overall_score:.2%} ({self._report.metrics.score_grade})",
            f"Approved: {'Yes' if self._report.approved else 'No'}",
            f"Duration: {self._report.review_duration:.1f}s",
            "",
            f"Issues: {self._report.metrics.total_issues}",
        ]
        for sev, count in self._report.metrics.issues_by_severity.items():
            lines.append(f"  {sev}: {count}")

        if self._report.suggestions:
            lines.append(f"\nTop Suggestions ({len(self._report.suggestions)}):")
            sorted_sugs = sorted(self._report.suggestions, key=lambda s: s.priority, reverse=True)
            for sug in sorted_sugs[:5]:
                lines.append(f"  [{sug.category.name}] {sug.title}")

        return "\n".join(lines)

    def get_issues_by_severity(self, severity: IssueSeverity) -> List[CodeIssue]:
        """Get all issues of a specific severity level."""
        if self._report is None:
            return []
        return [i for i in self._report.issues if i.severity == severity]

    def get_issues_by_category(self, category: IssueCategory) -> List[CodeIssue]:
        """Get all issues of a specific category."""
        if self._report is None:
            return []
        return [i for i in self._report.issues if i.category == category]

    def get_issues_for_file(self, filename: str) -> List[CodeIssue]:
        """Get all issues for a specific file."""
        if self._report is None:
            return []
        return [i for i in self._report.issues if i.file_path == filename]

    def get_critical_issues(self) -> List[CodeIssue]:
        """Get all critical severity issues."""
        return self.get_issues_by_severity(IssueSeverity.CRITICAL)

    def get_high_priority_suggestions(self, min_priority: int = 7) -> List[ReviewSuggestion]:
        """Get suggestions with priority above threshold."""
        if self._report is None:
            return []
        return [s for s in self._report.suggestions if s.priority >= min_priority]

    def get_auto_fixable_issues(self) -> List[CodeIssue]:
        """Get issues that are auto-fixable."""
        if self._report is None:
            return []
        return [i for i in self._report.issues if i.auto_fixable]

    def review_single_file(self, filename: str, content: str) -> ReviewReport:
        """Review a single code file and return a report."""
        return self.review([{"filename": filename, "content": content}])

    def compare_reviews(
        self,
        other_report: ReviewReport,
    ) -> Dict[str, Any]:
        """Compare this review with another review report."""
        if self._report is None or other_report is None:
            return {"error": "No report to compare"}

        score_diff = self._report.metrics.overall_score - other_report.metrics.overall_score
        issue_diff = self._report.metrics.total_issues - other_report.metrics.total_issues

        return {
            "score_difference": round(score_diff, 3),
            "issue_difference": issue_diff,
            "this_score": round(self._report.metrics.overall_score, 3),
            "other_score": round(other_report.metrics.overall_score, 3),
            "improved": score_diff > 0,
        }

    def get_review_trends(self) -> Dict[str, Any]:
        """Analyze trends from the review data."""
        if self._report is None:
            return {}

        category_counts: Dict[str, int] = {}
        for issue in self._report.issues:
            cat = issue.category.name
            category_counts[cat] = category_counts.get(cat, 0) + 1

        most_common = max(category_counts.items(), key=lambda x: x[1]) if category_counts else ("NONE", 0)

        return {
            "total_issues": self._report.metrics.total_issues,
            "most_common_category": most_common[0],
            "most_common_count": most_common[1],
            "category_distribution": category_counts,
            "has_critical": self._report.metrics.critical_count > 0,
            "approved": self._report.approved,
        }

    def __repr__(self) -> str:
        if self._report:
            return (
                f"ReviewerPattern(score={self._report.metrics.overall_score:.2f}, "
                f"issues={self._report.metrics.total_issues})"
            )
        return "ReviewerPattern(no report)"
