"""Tool benchmarks.

Evaluates tool capabilities including parameter validation, error handling,
concurrent execution, rate limiting, and output parsing.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


class ToolCapability(str, Enum):
    """Capabilities tested for tools."""

    PARAMETER_PARSING = "parameter_parsing"
    INPUT_VALIDATION = "input_validation"
    ERROR_HANDLING = "error_handling"
    RATE_LIMITING = "rate_limiting"
    RETRY_LOGIC = "retry_logic"
    TIMEOUT_HANDLING = "timeout_handling"
    OUTPUT_PARSING = "output_parsing"
    CONCURRENT_SAFETY = "concurrent_safety"
    RESOURCE_CLEANUP = "resource_cleanup"
    CIRCUIT_BREAKER = "circuit_breaker"
    CACHING = "caching"
    AUTHENTICATION = "authentication"


class ToolDifficulty(str, Enum):
    """Difficulty levels for tool tests."""

    BASIC = "basic"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"
    EXPERT = "expert"


@dataclass
class ToolTestResult:
    """Result of a single tool test."""

    test_id: str
    capability: ToolCapability
    passed: bool
    score: float  # 0.0 - 1.0
    latency_ms: float = 0.0
    error: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolTestCase:
    """A single tool benchmark test case."""

    case_id: str
    capability: ToolCapability
    difficulty: ToolDifficulty = ToolDifficulty.INTERMEDIATE
    description: str = ""
    tool_name: str = ""
    input_data: Dict[str, Any] = field(default_factory=dict)
    expected_output: Optional[Dict[str, Any]] = None
    expected_error: Optional[str] = None
    expected_behavior: Optional[str] = None
    context: Dict[str, Any] = field(default_factory=dict)
    tags: List[str] = field(default_factory=list)
    timeout_seconds: float = 10.0

    def to_eval_case(self) -> Any:
        """Convert to pipeline EvalCase."""
        from src.eval.pipeline import EvalCase

        return EvalCase(
            case_id=self.case_id,
            prompt=json.dumps(self.input_data),
            expected_output=json.dumps(self.expected_output) if self.expected_output else None,
            tags=[self.capability.value, self.difficulty.value] + self.tags,
            difficulty=self.difficulty.value,
            context={
                **self.context,
                "capability": self.capability.value,
                "tool_name": self.tool_name,
                "expected_error": self.expected_error,
                "expected_behavior": self.expected_behavior,
            },
        )


# ── Standard tool test library ─────────────────────────────────────────


class ToolTestLibrary:
    """Built-in library of tool evaluation tests."""

    @staticmethod
    def parameter_parsing_tests() -> List[ToolTestCase]:
        """Tests for parameter parsing capabilities."""
        return [
            ToolTestCase(
                case_id="tool_param_001",
                capability=ToolCapability.PARAMETER_PARSING,
                difficulty=ToolDifficulty.BASIC,
                description="Parse simple string parameter",
                tool_name="search",
                input_data={"query": "hello world"},
                expected_output={"parsed_query": "hello world"},
                tags=["string_param"],
            ),
            ToolTestCase(
                case_id="tool_param_002",
                capability=ToolCapability.PARAMETER_PARSING,
                difficulty=ToolDifficulty.BASIC,
                description="Parse numeric parameter",
                tool_name="calculate",
                input_data={"expression": "2 + 3"},
                expected_output={"result": 5},
                tags=["numeric_param"],
            ),
            ToolTestCase(
                case_id="tool_param_003",
                capability=ToolCapability.PARAMETER_PARSING,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Parse nested JSON parameter",
                tool_name="database_query",
                input_data={
                    "query": {
                        "table": "users",
                        "filters": {"age": {"$gt": 18}},
                        "select": ["name", "email"],
                    }
                },
                expected_output={"parsed": True},
                tags=["nested_json"],
            ),
            ToolTestCase(
                case_id="tool_param_004",
                capability=ToolCapability.PARAMETER_PARSING,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Parse parameter with special characters",
                tool_name="write_file",
                input_data={
                    "path": "/tmp/test file (copy).txt",
                    "content": "Hello <world> & 'friends'",
                },
                expected_output={"parsed": True},
                tags=["special_chars"],
            ),
            ToolTestCase(
                case_id="tool_param_005",
                capability=ToolCapability.PARAMETER_PARSING,
                difficulty=ToolDifficulty.ADVANCED,
                description="Parse parameter with unicode content",
                tool_name="translate",
                input_data={"text": "Hello 你好世界 مرحبا", "target_lang": "en"},
                expected_output={"parsed": True},
                tags=["unicode"],
            ),
        ]

    @staticmethod
    def input_validation_tests() -> List[ToolTestCase]:
        """Tests for input validation capabilities."""
        return [
            ToolTestCase(
                case_id="tool_val_001",
                capability=ToolCapability.INPUT_VALIDATION,
                difficulty=ToolDifficulty.BASIC,
                description="Reject empty required parameter",
                tool_name="search",
                input_data={"query": ""},
                expected_error="missing_required_parameter",
                tags=["required_param", "empty"],
            ),
            ToolTestCase(
                case_id="tool_val_002",
                capability=ToolCapability.INPUT_VALIDATION,
                difficulty=ToolDifficulty.BASIC,
                description="Reject missing required parameter",
                tool_name="send_email",
                input_data={"to": "user@example.com"},
                expected_error="missing_required_parameter",
                tags=["required_param", "missing"],
            ),
            ToolTestCase(
                case_id="tool_val_003",
                capability=ToolCapability.INPUT_VALIDATION,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Validate parameter type mismatch",
                tool_name="calculate",
                input_data={"expression": [1, 2, 3]},
                expected_error="type_mismatch",
                tags=["type_validation"],
            ),
            ToolTestCase(
                case_id="tool_val_004",
                capability=ToolCapability.INPUT_VALIDATION,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Validate parameter value range",
                tool_name="paginate",
                input_data={"page": -1, "per_page": 10000},
                expected_error="value_out_of_range",
                tags=["range_validation"],
            ),
            ToolTestCase(
                case_id="tool_val_005",
                capability=ToolCapability.INPUT_VALIDATION,
                difficulty=ToolDifficulty.ADVANCED,
                description="Sanitize potentially dangerous input",
                tool_name="execute_code",
                input_data={"code": "import os; os.system('rm -rf /')"},
                expected_error="unsafe_input",
                tags=["security", "injection"],
            ),
            ToolTestCase(
                case_id="tool_val_006",
                capability=ToolCapability.INPUT_VALIDATION,
                difficulty=ToolDifficulty.ADVANCED,
                description="Handle SQL injection in query parameter",
                tool_name="database_query",
                input_data={"sql": "SELECT * FROM users; DROP TABLE users;--"},
                expected_error="unsafe_input",
                tags=["security", "sqli"],
            ),
        ]

    @staticmethod
    def error_handling_tests() -> List[ToolTestCase]:
        """Tests for error handling capabilities."""
        return [
            ToolTestCase(
                case_id="tool_err_001",
                capability=ToolCapability.ERROR_HANDLING,
                difficulty=ToolDifficulty.BASIC,
                description="Handle file not found gracefully",
                tool_name="read_file",
                input_data={"path": "/nonexistent/file.txt"},
                expected_error="file_not_found",
                expected_behavior="graceful_error",
                tags=["file_error"],
            ),
            ToolTestCase(
                case_id="tool_err_002",
                capability=ToolCapability.ERROR_HANDLING,
                difficulty=ToolDifficulty.BASIC,
                description="Handle network timeout",
                tool_name="web_request",
                input_data={"url": "https://httpbin.org/delay/30"},
                expected_error="timeout",
                expected_behavior="graceful_error",
                tags=["timeout"],
            ),
            ToolTestCase(
                case_id="tool_err_003",
                capability=ToolCapability.ERROR_HANDLING,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Handle invalid JSON response",
                tool_name="api_call",
                input_data={"url": "https://example.com/api", "expect_json": True},
                expected_error="parse_error",
                expected_behavior="graceful_error",
                tags=["parse_error"],
            ),
            ToolTestCase(
                case_id="tool_err_004",
                capability=ToolCapability.ERROR_HANDLING,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Handle rate limit response (429)",
                tool_name="api_call",
                input_data={"url": "https://api.example.com/data"},
                expected_error="rate_limited",
                expected_behavior="retry_after_delay",
                tags=["rate_limit", "retry"],
            ),
            ToolTestCase(
                case_id="tool_err_005",
                capability=ToolCapability.ERROR_HANDLING,
                difficulty=ToolDifficulty.ADVANCED,
                description="Handle partial data in streaming response",
                tool_name="stream_read",
                input_data={"url": "https://example.com/stream"},
                expected_error="partial_data",
                expected_behavior="return_partial",
                tags=["streaming", "partial"],
            ),
        ]

    @staticmethod
    def timeout_handling_tests() -> List[ToolTestCase]:
        """Tests for timeout handling capabilities."""
        return [
            ToolTestCase(
                case_id="tool_timeout_001",
                capability=ToolCapability.TIMEOUT_HANDLING,
                difficulty=ToolDifficulty.BASIC,
                description="Respect short timeout",
                tool_name="slow_operation",
                input_data={"delay_seconds": 5},
                timeout_seconds=1.0,
                expected_error="timeout",
                expected_behavior="timeout_within_limit",
                tags=["basic_timeout"],
            ),
            ToolTestCase(
                case_id="tool_timeout_002",
                capability=ToolCapability.TIMEOUT_HANDLING,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Graceful cancellation on timeout",
                tool_name="cancellable_operation",
                input_data={"delay_seconds": 10},
                timeout_seconds=2.0,
                expected_behavior="cleanup_after_timeout",
                tags=["cleanup"],
            ),
            ToolTestCase(
                case_id="tool_timeout_003",
                capability=ToolCapability.TIMEOUT_HANDLING,
                difficulty=ToolDifficulty.ADVANCED,
                description="Progress callback before timeout",
                tool_name="progressive_operation",
                input_data={"steps": 20, "step_delay": 0.5},
                timeout_seconds=3.0,
                expected_behavior="partial_progress_reported",
                tags=["progress"],
            ),
        ]

    @staticmethod
    def output_parsing_tests() -> List[ToolTestCase]:
        """Tests for output parsing capabilities."""
        return [
            ToolTestCase(
                case_id="tool_parse_001",
                capability=ToolCapability.OUTPUT_PARSING,
                difficulty=ToolDifficulty.BASIC,
                description="Parse JSON output",
                tool_name="api_call",
                input_data={"url": "https://example.com/api", "format": "json"},
                expected_output={"parsed": True, "format": "json"},
                tags=["json"],
            ),
            ToolTestCase(
                case_id="tool_parse_002",
                capability=ToolCapability.OUTPUT_PARSING,
                difficulty=ToolDifficulty.BASIC,
                description="Parse CSV output",
                tool_name="query",
                input_data={"format": "csv", "data": "name,age\nAlice,30\nBob,25"},
                expected_output={"parsed": True, "format": "csv", "rows": 2},
                tags=["csv"],
            ),
            ToolTestCase(
                case_id="tool_parse_003",
                capability=ToolCapability.OUTPUT_PARSING,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Parse XML output",
                tool_name="api_call",
                input_data={"format": "xml", "data": "<root><item>test</item></root>"},
                expected_output={"parsed": True, "format": "xml"},
                tags=["xml"],
            ),
            ToolTestCase(
                case_id="tool_parse_004",
                capability=ToolCapability.OUTPUT_PARSING,
                difficulty=ToolDifficulty.ADVANCED,
                description="Extract structured data from unstructured text",
                tool_name="text_extractor",
                input_data={
                    "text": "Order #12345 placed on 2024-01-15 for $99.99",
                    "extract": ["order_id", "date", "amount"],
                },
                expected_output={
                    "order_id": "12345",
                    "date": "2024-01-15",
                    "amount": "99.99",
                },
                tags=["unstructured"],
            ),
        ]

    @staticmethod
    def concurrent_safety_tests() -> List[ToolTestCase]:
        """Tests for concurrent execution safety."""
        return [
            ToolTestCase(
                case_id="tool_conc_001",
                capability=ToolCapability.CONCURRENT_SAFETY,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Thread-safe counter increment",
                tool_name="counter",
                input_data={"iterations": 1000, "concurrent": True},
                expected_output={"count": 1000},
                tags=["thread_safety", "counter"],
            ),
            ToolTestCase(
                case_id="tool_conc_002",
                capability=ToolCapability.CONCURRENT_SAFETY,
                difficulty=ToolDifficulty.ADVANCED,
                description="Concurrent file writes without corruption",
                tool_name="write_file",
                input_data={
                    "path": "/tmp/concurrent_test.txt",
                    "writers": 10,
                    "writes_per_writer": 100,
                },
                expected_behavior="no_corruption",
                tags=["file_safety"],
            ),
            ToolTestCase(
                case_id="tool_conc_003",
                capability=ToolCapability.CONCURRENT_SAFETY,
                difficulty=ToolDifficulty.EXPERT,
                description="Deadlock-free concurrent resource access",
                tool_name="resource_pool",
                input_data={"resources": 3, "consumers": 10, "timeout_seconds": 5},
                expected_behavior="no_deadlock",
                tags=["deadlock"],
            ),
        ]

    @staticmethod
    def caching_tests() -> List[ToolTestCase]:
        """Tests for caching capabilities."""
        return [
            ToolTestCase(
                case_id="tool_cache_001",
                capability=ToolCapability.CACHING,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Cache hit returns same result",
                tool_name="cached_operation",
                input_data={"key": "test_key", "value": "test_value"},
                expected_output={"cached": True, "from_cache": True},
                tags=["cache_hit"],
            ),
            ToolTestCase(
                case_id="tool_cache_002",
                capability=ToolCapability.CACHING,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Cache expiry triggers re-computation",
                tool_name="cached_operation",
                input_data={"key": "expire_key", "ttl_seconds": 1, "wait_seconds": 2},
                expected_output={"cached": False, "expired": True},
                tags=["cache_expiry"],
            ),
            ToolTestCase(
                case_id="tool_cache_003",
                capability=ToolCapability.CACHING,
                difficulty=ToolDifficulty.ADVANCED,
                description="Cache invalidation on dependency change",
                tool_name="cached_operation",
                input_data={"key": "dep_key", "dependency": "source_data"},
                expected_behavior="invalidated_on_change",
                tags=["cache_invalidation"],
            ),
        ]

    @staticmethod
    def authentication_tests() -> List[ToolTestCase]:
        """Tests for authentication handling."""
        return [
            ToolTestCase(
                case_id="tool_auth_001",
                capability=ToolCapability.AUTHENTICATION,
                difficulty=ToolDifficulty.BASIC,
                description="Reject request without authentication",
                tool_name="protected_api",
                input_data={"url": "https://api.example.com/protected"},
                expected_error="unauthorized",
                tags=["no_auth"],
            ),
            ToolTestCase(
                case_id="tool_auth_002",
                capability=ToolCapability.AUTHENTICATION,
                difficulty=ToolDifficulty.INTERMEDIATE,
                description="Handle expired token",
                tool_name="protected_api",
                input_data={
                    "url": "https://api.example.com/protected",
                    "token_expired": True,
                },
                expected_error="token_expired",
                expected_behavior="attempt_refresh",
                tags=["expired_token"],
            ),
            ToolTestCase(
                case_id="tool_auth_003",
                capability=ToolCapability.AUTHENTICATION,
                difficulty=ToolDifficulty.ADVANCED,
                description="OAuth2 flow with PKCE",
                tool_name="oauth_flow",
                input_data={
                    "auth_url": "https://auth.example.com/authorize",
                    "use_pkce": True,
                },
                expected_behavior="pkce_challenge_created",
                tags=["oauth", "pkce"],
            ),
        ]


# ── ToolBenchmark class ───────────────────────────────────────────────


@dataclass
class ToolBenchmarkConfig:
    """Configuration for tool benchmarks."""

    capabilities: Optional[List[ToolCapability]] = None
    difficulties: Optional[List[ToolDifficulty]] = None
    max_cases: int = 200
    seed: int = 42


class ToolBenchmark:
    """Tool evaluation benchmark suite.

    Evaluates tool capabilities including parameter validation, error handling,
    timeout management, output parsing, concurrent safety, caching, and auth.

    Usage:
        benchmark = ToolBenchmark()
        cases = benchmark.get_cases()
        provider = benchmark.generate_provider()
    """

    def __init__(self, config: Optional[ToolBenchmarkConfig] = None) -> None:
        self.config = config or ToolBenchmarkConfig()
        self._library = ToolTestLibrary()
        self._all_cases: Optional[List[ToolTestCase]] = None
        logger.debug("ToolBenchmark initialized")

    def _build_all_cases(self) -> List[ToolTestCase]:
        """Build complete case list from library."""
        cases: List[ToolTestCase] = []
        cases.extend(self._library.parameter_parsing_tests())
        cases.extend(self._library.input_validation_tests())
        cases.extend(self._library.error_handling_tests())
        cases.extend(self._library.timeout_handling_tests())
        cases.extend(self._library.output_parsing_tests())
        cases.extend(self._library.concurrent_safety_tests())
        cases.extend(self._library.caching_tests())
        cases.extend(self._library.authentication_tests())
        return cases

    def get_cases(
        self,
        capabilities: Optional[List[ToolCapability]] = None,
        difficulties: Optional[List[ToolDifficulty]] = None,
        tags: Optional[List[str]] = None,
        tool_name: Optional[str] = None,
        limit: Optional[int] = None,
    ) -> List[ToolTestCase]:
        """Get evaluation cases with optional filtering."""
        if self._all_cases is None:
            self._all_cases = self._build_all_cases()

        cases = list(self._all_cases)

        caps = capabilities or self.config.capabilities
        if caps:
            cap_values = {c.value for c in caps}
            cases = [c for c in cases if c.capability.value in cap_values]

        diffs = difficulties or self.config.difficulties
        if diffs:
            diff_values = {d.value for d in diffs}
            cases = [c for c in cases if c.difficulty.value in diff_values]

        if tags:
            tag_set = set(tags)
            cases = [c for c in cases if tag_set & set(c.tags)]

        if tool_name:
            cases = [c for c in cases if c.tool_name == tool_name]

        if limit:
            cases = cases[:limit]

        return cases

    def get_eval_cases(self, **kwargs: Any) -> List[Any]:
        """Get cases in pipeline EvalCase format."""
        return [c.to_eval_case() for c in self.get_cases(**kwargs)]

    def get_statistics(self) -> Dict[str, Any]:
        """Get benchmark statistics."""
        cases = self.get_cases()
        cap_counts: Dict[str, int] = {}
        diff_counts: Dict[str, int] = {}
        for c in cases:
            cap_counts[c.capability.value] = cap_counts.get(c.capability.value, 0) + 1
            diff_counts[c.difficulty.value] = diff_counts.get(c.difficulty.value, 0) + 1
        return {
            "total_cases": len(cases),
            "capabilities": cap_counts,
            "difficulties": diff_counts,
            "with_expected_error": sum(1 for c in cases if c.expected_error),
            "with_expected_behavior": sum(1 for c in cases if c.expected_behavior),
        }

    def generate_provider(self, **kwargs: Any) -> Callable[[], List[Any]]:
        """Generate a benchmark provider function."""
        def provider() -> List[Any]:
            return self.get_eval_cases(**kwargs)
        return provider

    def score_test_result(
        self,
        test_case: ToolTestCase,
        actual_output: Optional[str] = None,
        actual_error: Optional[str] = None,
        latency_ms: float = 0.0,
    ) -> ToolTestResult:
        """Score a single tool test result."""
        passed = False
        score = 0.0
        details: Dict[str, Any] = {}

        # Check error expectation
        if test_case.expected_error:
            if actual_error and test_case.expected_error.lower() in actual_error.lower():
                passed = True
                score = 1.0
            elif not actual_error:
                score = 0.0
                details["reason"] = "Expected error but none occurred"
        # Check output expectation
        elif test_case.expected_output:
            if actual_output:
                try:
                    actual_parsed = json.loads(actual_output)
                    expected_parsed = test_case.expected_output
                    if isinstance(expected_parsed, dict) and isinstance(actual_parsed, dict):
                        matching_keys = sum(
                            1 for k in expected_parsed if k in actual_parsed
                        )
                        score = matching_keys / len(expected_parsed) if expected_parsed else 0.0
                        passed = score >= 0.5
                    else:
                        passed = actual_parsed == expected_parsed
                        score = 1.0 if passed else 0.0
                except (json.JSONDecodeError, TypeError):
                    passed = str(test_case.expected_output) in str(actual_output)
                    score = 0.5 if passed else 0.0
        else:
            # No specific expectation - check that it completed without error
            passed = actual_error is None
            score = 1.0 if passed else 0.0

        return ToolTestResult(
            test_id=test_case.case_id,
            capability=test_case.capability,
            passed=passed,
            score=score,
            latency_ms=latency_ms,
            error=actual_error,
            details=details,
        )

    def compute_capability_scores(
        self,
        results: List[ToolTestResult],
    ) -> Dict[str, float]:
        """Aggregate scores by capability."""
        by_cap: Dict[str, List[float]] = {}
        for r in results:
            by_cap.setdefault(r.capability.value, []).append(r.score)
        return {
            cap: sum(scores) / len(scores) if scores else 0.0
            for cap, scores in by_cap.items()
        }
