"""Code generation pattern implementation for the Multi-Agent Engineering System.

Provides a pattern for iterative code writing, review, and test generation.
"""

from __future__ import annotations

import abc
import json
import logging
import re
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


class CodeLanguage(Enum):
    """Supported programming languages."""

    PYTHON = auto()
    JAVASCRIPT = auto()
    TYPESCRIPT = auto()
    JAVA = auto()
    GO = auto()
    RUST = auto()
    CPP = auto()
    CSHARP = auto()
    RUBY = auto()
    SWIFT = auto()
    KOTLIN = auto()
    UNKNOWN = auto()


class GenerationPhase(Enum):
    """Phases of code generation."""

    ANALYZE = auto()
    DESIGN = auto()
    IMPLEMENT = auto()
    TEST = auto()
    REVIEW = auto()
    REFACTOR = auto()
    COMPLETE = auto()


@dataclass
class CodeFile:
    """A generated code file."""

    file_id: str
    filename: str
    language: CodeLanguage
    content: str
    description: str = ""
    line_count: int = 0
    function_count: int = 0
    class_count: int = 0
    complexity_score: float = 0.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.line_count == 0:
            self.line_count = self.content.count("\n") + 1

    @property
    def size_bytes(self) -> int:
        return len(self.content.encode("utf-8"))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "file_id": self.file_id,
            "filename": self.filename,
            "language": self.language.name,
            "line_count": self.line_count,
            "size_bytes": self.size_bytes,
            "description": self.description,
        }


@dataclass
class TestSuite:
    """A generated test suite."""

    suite_id: str
    test_file: CodeFile
    test_count: int = 0
    coverage_estimate: float = 0.0
    test_cases: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "suite_id": self.suite_id,
            "test_count": self.test_count,
            "coverage_estimate": round(self.coverage_estimate, 3),
        }


@dataclass
class CodeReview:
    """Review results for generated code."""

    review_id: str
    file_id: str
    issues: List[Dict[str, Any]] = field(default_factory=list)
    suggestions: List[str] = field(default_factory=list)
    quality_score: float = 0.0
    readability_score: float = 0.0
    maintainability_score: float = 0.0
    severity_counts: Dict[str, int] = field(default_factory=dict)

    @property
    def total_issues(self) -> int:
        return len(self.issues)

    @property
    def has_critical_issues(self) -> bool:
        return self.severity_counts.get("critical", 0) > 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "review_id": self.review_id,
            "total_issues": self.total_issues,
            "quality_score": round(self.quality_score, 3),
            "readability_score": round(self.readability_score, 3),
            "severity_counts": self.severity_counts,
        }


@dataclass
class GenerationPlan:
    """Plan for code generation."""

    plan_id: str
    task: str
    language: CodeLanguage
    files: List[Dict[str, str]] = field(default_factory=list)
    design: str = ""
    dependencies: List[str] = field(default_factory=list)
    test_strategy: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "task": self.task,
            "language": self.language.name,
            "files_planned": len(self.files),
            "dependencies": self.dependencies,
        }


class CodeAnalyzer:
    """Analyzes code requirements and structure."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def analyze_task(self, task: str) -> Dict[str, Any]:
        if self._llm_fn:
            return self._llm_analyze(task)
        return self._heuristic_analyze(task)

    def _heuristic_analyze(self, task: str) -> Dict[str, Any]:
        task_lower = task.lower()
        language = CodeLanguage.PYTHON
        if any(w in task_lower for w in ["javascript", "js", "node", "react"]):
            language = CodeLanguage.JAVASCRIPT
        elif any(w in task_lower for w in ["typescript", "ts"]):
            language = CodeLanguage.TYPESCRIPT
        elif any(w in task_lower for w in ["java"]):
            language = CodeLanguage.JAVA
        elif any(w in task_lower for w in ["go", "golang"]):
            language = CodeLanguage.GO
        elif any(w in task_lower for w in ["rust"]):
            language = CodeLanguage.RUST
        elif any(w in task_lower for w in ["c++", "cpp"]):
            language = CodeLanguage.CPP
        elif any(w in task_lower for w in ["c#", "csharp"]):
            language = CodeLanguage.CSHARP
        elif any(w in task_lower for w in ["ruby"]):
            language = CodeLanguage.RUBY

        has_api = any(w in task_lower for w in ["api", "endpoint", "route", "server"])
        has_db = any(w in task_lower for w in ["database", "db", "sql", "model", "orm"])
        has_test = any(w in task_lower for w in ["test", "spec", "unit test"])

        return {
            "language": language,
            "has_api": has_api,
            "has_database": has_db,
            "has_test": has_test,
            "complexity": "medium",
            "estimated_files": 2 if has_api else 1,
        }

    def _llm_analyze(self, task: str) -> Dict[str, Any]:
        prompt = (
            f"Analyze this coding task:\n{task}\n\n"
            'Respond with JSON: {"language": "<name>", "files": ["<file>"],'
            ' "dependencies": ["<dep>"], "complexity": "<low|medium|high>",'
            ' "design": "<brief design>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            lang_str = parsed.get("language", "python").lower()
            lang_map = {
                "python": CodeLanguage.PYTHON, "javascript": CodeLanguage.JAVASCRIPT,
                "typescript": CodeLanguage.TYPESCRIPT, "java": CodeLanguage.JAVA,
                "go": CodeLanguage.GO, "rust": CodeLanguage.RUST,
                "c++": CodeLanguage.CPP, "csharp": CodeLanguage.CSHARP,
                "ruby": CodeLanguage.RUBY,
            }
            parsed["language"] = lang_map.get(lang_str, CodeLanguage.UNKNOWN)
            return parsed
        except Exception as exc:
            logger.warning("LLM analysis failed: %s", exc)
            return self._heuristic_analyze(task)


class CodeGenerator:
    """Generates code based on analysis."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def generate(
        self,
        task: str,
        analysis: Dict[str, Any],
        review_feedback: Optional[List[str]] = None,
    ) -> CodeFile:
        if self._llm_fn:
            return self._llm_generate(task, analysis, review_feedback)
        return self._stub_generate(task, analysis)

    def _stub_generate(self, task: str, analysis: Dict[str, Any]) -> CodeFile:
        lang = analysis.get("language", CodeLanguage.PYTHON)
        ext_map = {
            CodeLanguage.PYTHON: "py", CodeLanguage.JAVASCRIPT: "js",
            CodeLanguage.TYPESCRIPT: "ts", CodeLanguage.JAVA: "java",
            CodeLanguage.GO: "go", CodeLanguage.RUST: "rs",
            CodeLanguage.CPP: "cpp", CodeLanguage.CSHARP: "cs",
            CodeLanguage.RUBY: "rb",
        }
        ext = ext_map.get(lang, "txt")
        filename = f"solution.{ext}"

        content = f'"""Solution for: {task[:100]}"""\n\n'
        content += f"# Generated code for: {task[:200]}\n"
        content += "# TODO: Implement the actual solution\n\n"
        content += "def main():\n"
        content += '    """Main entry point."""\n'
        content += "    pass\n\n\n"
        content += 'if __name__ == "__main__":\n'
        content += "    main()\n"

        return CodeFile(
            file_id=str(uuid.uuid4())[:8],
            filename=filename,
            language=lang,
            content=content,
            description=f"Generated solution for: {task[:100]}",
        )

    def _llm_generate(
        self,
        task: str,
        analysis: Dict[str, Any],
        review_feedback: Optional[List[str]] = None,
    ) -> CodeFile:
        lang = analysis.get("language", CodeLanguage.PYTHON)
        feedback_context = ""
        if review_feedback:
            feedback_context = "Previous review feedback:\n" + "\n".join(
                f"- {f}" for f in review_feedback[:5]
            ) + "\n\nAddress these issues.\n"

        prompt = (
            f"Write production-quality code for:\n{task}\n\n"
            f"Language: {lang.name}\n"
            f"Design: {analysis.get('design', 'N/A')}\n"
            f"{feedback_context}\n"
            "Provide complete, working code.\n"
            'Respond with JSON: {"filename": "<name>", "content": "<code>",'
            ' "description": "<brief>"}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            content = parsed.get("content", "")
            return CodeFile(
                file_id=str(uuid.uuid4())[:8],
                filename=parsed.get("filename", f"solution.{lang.name.lower()}"),
                language=lang,
                content=content,
                description=parsed.get("description", task[:100]),
            )
        except Exception as exc:
            logger.warning("LLM generation failed: %s", exc)
            return self._stub_generate(task, analysis)


class TestGenerator:
    """Generates tests for code."""

    def __init__(self, llm_fn: Optional[Callable[[str], str]] = None) -> None:
        self._llm_fn = llm_fn

    def generate(self, code_file: CodeFile, task: str) -> TestSuite:
        if self._llm_fn:
            return self._llm_generate_tests(code_file, task)
        return self._stub_generate_tests(code_file)

    def _stub_generate_tests(self, code_file: CodeFile) -> TestSuite:
        ext = code_file.filename.rsplit(".", 1)[-1] if "." in code_file.filename else "py"
        test_filename = f"test_{code_file.filename}"

        if ext == "py":
            test_content = (
                'import unittest\n\n\n'
                f'class Test{code_file.filename.replace(".", "_").title()}(unittest.TestCase):\n'
                "    def setUp(self):\n"
                "        pass\n\n"
                "    def test_main(self):\n"
                '        """Test main functionality."""\n'
                "        self.assertTrue(True)\n\n\n"
                'if __name__ == "__main__":\n'
                "    unittest.main()\n"
            )
        elif ext in ("js", "ts"):
            test_content = (
                f"describe('{code_file.filename}', () => {{\n"
                "  it('should work correctly', () => {\n"
                "    expect(true).toBe(true);\n"
                "  });\n"
                "});\n"
            )
        else:
            test_content = f"// Tests for {code_file.filename}\n// TODO: Add tests\n"

        test_file = CodeFile(
            file_id=str(uuid.uuid4())[:8],
            filename=test_filename,
            language=code_file.language,
            content=test_content,
            description=f"Tests for {code_file.filename}",
        )

        return TestSuite(
            suite_id=str(uuid.uuid4())[:8],
            test_file=test_file,
            test_count=1,
            coverage_estimate=0.3,
        )

    def _llm_generate_tests(self, code_file: CodeFile, task: str) -> TestSuite:
        prompt = (
            f"Generate comprehensive tests for this code:\n\n"
            f"File: {code_file.filename}\n"
            f"Task: {task}\n"
            f"Code:\n{code_file.content[:3000]}\n\n"
            "Write unit tests covering main functionality and edge cases.\n"
            'Respond with JSON: {"filename": "<test_filename>", "content": "<test_code>",'
            ' "test_count": <int>, "coverage_estimate": <0.0-1.0>}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            test_file = CodeFile(
                file_id=str(uuid.uuid4())[:8],
                filename=parsed.get("filename", f"test_{code_file.filename}"),
                language=code_file.language,
                content=parsed.get("content", ""),
                description=f"Tests for {code_file.filename}",
            )
            return TestSuite(
                suite_id=str(uuid.uuid4())[:8],
                test_file=test_file,
                test_count=int(parsed.get("test_count", 0)),
                coverage_estimate=float(parsed.get("coverage_estimate", 0.5)),
            )
        except Exception as exc:
            logger.warning("LLM test generation failed: %s", exc)
            return self._stub_generate_tests(code_file)


class CoderPattern:
    """Code generation pattern with review and test generation.

    Executes a code generation loop: analyze -> design -> implement -> test -> review -> refactor.
    """

    def __init__(
        self,
        llm_fn: Optional[Callable[[str], str]] = None,
        max_review_rounds: int = 3,
        quality_threshold: float = 0.7,
    ) -> None:
        self._llm_fn = llm_fn
        self._max_review_rounds = max_review_rounds
        self._quality_threshold = quality_threshold

        self._analyzer = CodeAnalyzer(llm_fn=llm_fn)
        self._generator = CodeGenerator(llm_fn=llm_fn)
        self._test_gen = TestGenerator(llm_fn=llm_fn)

        self._files: List[CodeFile] = []
        self._tests: List[TestSuite] = []
        self._reviews: List[CodeReview] = []
        self._phase = GenerationPhase.ANALYZE
        self._analysis: Dict[str, Any] = {}
        self._review_round: int = 0
        self._review_feedback: List[str] = []

    @property
    def files(self) -> List[CodeFile]:
        return list(self._files)

    @property
    def tests(self) -> List[TestSuite]:
        return list(self._tests)

    @property
    def reviews(self) -> List[CodeReview]:
        return list(self._reviews)

    @property
    def best_file(self) -> Optional[CodeFile]:
        if not self._files:
            return None
        if self._reviews:
            scored = []
            for f in self._files:
                review = next((r for r in self._reviews if r.file_id == f.file_id), None)
                score = review.quality_score if review else 0.5
                scored.append((score, f))
            scored.sort(key=lambda x: x[0], reverse=True)
            return scored[0][1]
        return self._files[0]

    def generate(self, task: str) -> CodeFile:
        self._phase = GenerationPhase.ANALYZE
        self._analysis = self._analyzer.analyze_task(task)

        self._phase = GenerationPhase.IMPLEMENT
        code_file = self._generator.generate(task, self._analysis)
        self._files.append(code_file)

        self._phase = GenerationPhase.TEST
        test_suite = self._test_gen.generate(code_file, task)
        self._tests.append(test_suite)

        self._phase = GenerationPhase.REVIEW
        self._review_round = 0
        while self._review_round < self._max_review_rounds:
            review = self._review_code(code_file, task)
            self._reviews.append(review)

            if review.quality_score >= self._quality_threshold:
                break

            self._review_feedback.extend(review.suggestions[:3])
            self._phase = GenerationPhase.REFACTOR
            code_file = self._generator.generate(task, self._analysis, self._review_feedback)
            self._files.append(code_file)
            self._review_round += 1

        self._phase = GenerationPhase.COMPLETE
        return self.best_file or code_file

    def _review_code(self, code_file: CodeFile, task: str) -> CodeReview:
        if self._llm_fn:
            return self._llm_review(code_file, task)
        return self._heuristic_review(code_file)

    def _heuristic_review(self, code_file: CodeFile) -> CodeReview:
        issues = []
        suggestions = []
        severity_counts: Dict[str, int] = {}

        content = code_file.content
        lines = content.split("\n")

        if len(lines) < 5:
            issues.append({"severity": "medium", "message": "Code is very short"})
            severity_counts["medium"] = severity_counts.get("medium", 0) + 1

        long_lines = [i + 1 for i, line in enumerate(lines) if len(line) > 120]
        if long_lines:
            issues.append({
                "severity": "low",
                "message": f"Long lines at: {long_lines[:5]}",
            })
            severity_counts["low"] = severity_counts.get("low", 0) + 1
            suggestions.append("Break long lines for readability")

        if content.count("TODO") > 0:
            issues.append({
                "severity": "medium",
                "message": f"Contains {content.count('TODO')} TODOs",
            })
            severity_counts["medium"] = severity_counts.get("medium", 0) + 1

        quality = max(0.3, min(1.0, 1.0 - len(issues) * 0.1))
        readability = max(0.3, min(1.0, 0.8 - len(long_lines) * 0.05))

        return CodeReview(
            review_id=str(uuid.uuid4())[:8],
            file_id=code_file.file_id,
            issues=issues,
            suggestions=suggestions,
            quality_score=quality,
            readability_score=readability,
            maintainability_score=(quality + readability) / 2,
            severity_counts=severity_counts,
        )

    def _llm_review(self, code_file: CodeFile, task: str) -> CodeReview:
        prompt = (
            f"Review this code for quality, correctness, and best practices.\n\n"
            f"Task: {task}\n"
            f"File: {code_file.filename}\n"
            f"Code:\n{code_file.content[:3000]}\n\n"
            "Respond with JSON:\n"
            '{"issues": [{"severity": "<low|medium|critical>", "message": "<desc>"}],'
            ' "suggestions": ["<suggestion>"],'
            ' "quality_score": <0.0-1.0>,'
            ' "readability_score": <0.0-1.0>}'
        )
        try:
            raw = self._llm_fn(prompt)
            parsed = json.loads(raw)
            severity_counts: Dict[str, int] = {}
            for issue in parsed.get("issues", []):
                sev = issue.get("severity", "low")
                severity_counts[sev] = severity_counts.get(sev, 0) + 1

            return CodeReview(
                review_id=str(uuid.uuid4())[:8],
                file_id=code_file.file_id,
                issues=parsed.get("issues", []),
                suggestions=parsed.get("suggestions", []),
                quality_score=float(parsed.get("quality_score", 0.5)),
                readability_score=float(parsed.get("readability_score", 0.5)),
                maintainability_score=float(parsed.get("quality_score", 0.5)),
                severity_counts=severity_counts,
            )
        except Exception as exc:
            logger.warning("LLM review failed: %s", exc)
            return self._heuristic_review(code_file)

    def format_output(self) -> str:
        lines = ["=== Code Generation Output ==="]
        for f in self._files:
            lines.append(f"\n--- {f.filename} ({f.language.name}, {f.line_count} lines) ---")
            lines.append(f.description)
        for t in self._tests:
            lines.append(f"\n--- Tests: {t.test_file.filename} ({t.test_count} tests) ---")
        for r in self._reviews:
            lines.append(f"\n--- Review: quality={r.quality_score:.2f}, issues={r.total_issues} ---")
        return "\n".join(lines)

    def get_file_by_name(self, filename: str) -> Optional[CodeFile]:
        """Get a generated file by its filename."""
        for f in self._files:
            if f.filename == filename:
                return f
        return None

    def get_latest_file(self) -> Optional[CodeFile]:
        """Get the most recently generated file."""
        return self._files[-1] if self._files else None

    def get_review_for_file(self, file_id: str) -> Optional[CodeReview]:
        """Get the review for a specific file."""
        for r in self._reviews:
            if r.file_id == file_id:
                return r
        return None

    def get_best_review_score(self) -> float:
        """Get the highest review quality score."""
        if not self._reviews:
            return 0.0
        return max(r.quality_score for r in self._reviews)

    def get_total_review_issues(self) -> int:
        """Get the total number of issues across all reviews."""
        return sum(r.total_issues for r in self._reviews)

    def get_all_suggestions(self) -> List[str]:
        """Get all suggestions from all reviews."""
        suggestions = []
        for r in self._reviews:
            suggestions.extend(r.suggestions)
        return suggestions

    def get_generation_stats(self) -> Dict[str, Any]:
        """Get statistics about the code generation process."""
        return {
            "files_generated": len(self._files),
            "tests_generated": len(self._tests),
            "reviews_completed": len(self._reviews),
            "review_rounds": self._review_round,
            "best_score": self.get_best_review_score(),
            "total_issues": self.get_total_review_issues(),
            "phase": self._phase.name,
            "total_lines": sum(f.line_count for f in self._files),
        }

    def get_file_content(self, filename: str) -> Optional[str]:
        """Get the content of a file by name."""
        f = self.get_file_by_name(filename)
        return f.content if f else None

    def get_test_content(self, filename: str) -> Optional[str]:
        """Get test file content for a given source filename."""
        for t in self._tests:
            if filename in t.test_file.filename:
                return t.test_file.content
        return None

    def __repr__(self) -> str:
        return (
            f"CoderPattern(files={len(self._files)}, "
            f"reviews={len(self._reviews)}, "
            f"phase={self._phase.name})"
        )
