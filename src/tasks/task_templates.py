"""Task templates for common engineering workflows.

Provides :class:`TaskTemplate` library with pre-built patterns for
research, code review, testing, deployment, data processing, and other
common engineering workflows. Templates support parameter substitution,
validation, and instantiation into concrete :class:`Task` objects.
"""

from __future__ import annotations

import copy
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Optional,
    Set,
    Tuple,
)

from .base import (
    Task,
    TaskPriority,
    TaskStatus,
    create_task,
    validate_task,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums & types
# ---------------------------------------------------------------------------


class TemplateCategory(Enum):
    RESEARCH = "research"
    CODE_REVIEW = "code_review"
    TESTING = "testing"
    DEPLOYMENT = "deployment"
    DATA_PROCESSING = "data_processing"
    DOCUMENTATION = "documentation"
    SECURITY = "security"
    MAINTENANCE = "maintenance"
    CUSTOM = "custom"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class TaskSpec:
    """Specification for a single task within a template."""

    name_template: str  # supports {param} substitution
    description_template: str = ""
    priority: TaskPriority = TaskPriority.NORMAL
    dependency_names: List[str] = field(default_factory=list)
    timeout_seconds: float = 300.0
    max_retries: int = 3
    tags: Set[str] = field(default_factory=set)
    metadata: Dict[str, Any] = field(default_factory=dict)
    executor_name: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name_template": self.name_template,
            "description_template": self.description_template,
            "priority": self.priority.value,
            "dependency_names": self.dependency_names,
            "timeout_seconds": self.timeout_seconds,
            "max_retries": self.max_retries,
            "tags": sorted(self.tags),
            "metadata": self.metadata,
            "executor_name": self.executor_name,
        }


@dataclass
class TemplateParameter:
    """A parameter that can be substituted into task templates."""

    name: str
    description: str = ""
    required: bool = True
    default: Any = None
    param_type: str = "str"  # str, int, float, bool, list
    choices: Optional[List[Any]] = None

    def validate(self, value: Any) -> Tuple[bool, str]:
        """Validate a parameter value. Returns (is_valid, error_message)."""
        if value is None:
            if self.required and self.default is None:
                return False, f"Parameter '{self.name}' is required"
            return True, ""
        if self.choices and value not in self.choices:
            return False, (
                f"Parameter '{self.name}' must be one of {self.choices}"
            )
        type_map = {
            "str": str,
            "int": int,
            "float": (int, float),
            "bool": bool,
            "list": list,
        }
        expected = type_map.get(self.param_type)
        if expected and not isinstance(value, expected):
            return False, (
                f"Parameter '{self.name}' must be {self.param_type}, "
                f"got {type(value).__name__}"
            )
        return True, ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "required": self.required,
            "default": self.default,
            "param_type": self.param_type,
            "choices": self.choices,
        }


@dataclass
class TemplateValidationResult:
    """Result of template validation."""

    valid: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "errors": self.errors,
            "warnings": self.warnings,
        }


# ---------------------------------------------------------------------------
# TaskTemplate
# ---------------------------------------------------------------------------


class TaskTemplate:
    """Reusable template for creating task workflows.

    A template defines a set of task specifications with parameterized names
    and descriptions. Parameters are substituted at instantiation time, and
    the template produces a list of concrete :class:`Task` objects with
    resolved dependencies.

    Example::

        template = TaskTemplate(
            name="Code Review",
            category=TemplateCategory.CODE_REVIEW,
            parameters=[
                TemplateParameter(name="repo", description="Repository name"),
                TemplateParameter(name="pr_number", description="PR number", param_type="int"),
            ],
            task_specs=[
                TaskSpec(name_template="Lint {repo} PR #{pr_number}", ...),
                TaskSpec(
                    name_template="Run tests for {repo}",
                    dependency_names=["Lint {repo} PR #{pr_number}"],
                ),
            ],
        )
        tasks = template.instantiate(repo="my-app", pr_number=42)
    """

    def __init__(
        self,
        name: str,
        category: TemplateCategory = TemplateCategory.CUSTOM,
        description: str = "",
        parameters: Optional[List[TemplateParameter]] = None,
        task_specs: Optional[List[TaskSpec]] = None,
        tags: Optional[Set[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.name = name
        self.category = category
        self.description = description
        self.parameters: List[TemplateParameter] = parameters or []
        self.task_specs: List[TaskSpec] = task_specs or []
        self.tags = tags or set()
        self.metadata = metadata or {}

    @property
    def parameter_names(self) -> List[str]:
        return [p.name for p in self.parameters]

    @property
    def task_count(self) -> int:
        return len(self.task_specs)

    def validate(self, params: Optional[Dict[str, Any]] = None) -> TemplateValidationResult:
        """Validate parameters against the template definition."""
        result = TemplateValidationResult()
        params = params or {}

        for param in self.parameters:
            value = params.get(param.name, param.default)
            valid, error = param.validate(value)
            if not valid:
                result.valid = False
                result.errors.append(error)

        spec_names = [s.name_template for s in self.task_specs]
        for spec in self.task_specs:
            for dep_name in spec.dependency_names:
                resolved = self._resolve_name(dep_name, params)
                if resolved not in spec_names and dep_name not in spec_names:
                    result.warnings.append(
                        f"Dependency '{dep_name}' does not match any task spec name"
                    )

        if not self.task_specs:
            result.warnings.append("Template has no task specifications")

        return result

    def instantiate(
        self,
        _task_id_factory: Optional[Callable[[], str]] = None,
        **params: Any,
    ) -> List[Task]:
        """Create concrete Task objects from this template.

        All required parameters must be provided (or have defaults).
        Returns a list of Tasks with resolved names, descriptions,
        and dependency references.
        """
        resolved_params: Dict[str, Any] = {}
        for param in self.parameters:
            if param.name in params:
                resolved_params[param.name] = params[param.name]
            elif param.default is not None:
                resolved_params[param.name] = param.default
            elif param.required:
                raise ValueError(f"Required parameter '{param.name}' not provided")

        validation = self.validate(resolved_params)
        if not validation.valid:
            raise ValueError(
                f"Template validation failed: {'; '.join(validation.errors)}"
            )

        spec_name_to_index: Dict[str, int] = {}
        for i, spec in enumerate(self.task_specs):
            resolved_name = self._resolve_name(spec.name_template, resolved_params)
            spec_name_to_index[spec.name_template] = i
            spec_name_to_index[resolved_name] = i

        tasks: List[Task] = []
        task_id_map: Dict[int, str] = {}

        for i, spec in enumerate(self.task_specs):
            name = self._resolve_name(spec.name_template, resolved_params)
            description = self._resolve_name(spec.description_template, resolved_params)

            task_id = _task_id_factory() if _task_id_factory else str(uuid.uuid4())
            task_id_map[i] = task_id

            tags = set(spec.tags)
            tags.add(f"template:{self.name}")

            metadata = dict(spec.metadata)
            metadata["template"] = self.name
            metadata["template_category"] = self.category.value
            metadata["resolved_params"] = resolved_params

            task = Task(
                task_id=task_id,
                name=name,
                description=description,
                priority=spec.priority,
                timeout_seconds=spec.timeout_seconds,
                max_retries=spec.max_retries,
                tags=tags,
                metadata=metadata,
            )
            tasks.append(task)

        for i, spec in enumerate(self.task_specs):
            task = tasks[i]
            for dep_name in spec.dependency_names:
                resolved_dep = self._resolve_name(dep_name, resolved_params)
                for j, other_spec in enumerate(self.task_specs):
                    other_resolved = self._resolve_name(
                        other_spec.name_template, resolved_params
                    )
                    if other_spec.name_template == dep_name or other_resolved == resolved_dep:
                        task.dependencies.add(task_id_map[j])
                        break

        logger.info(
            "Instantiated template '%s' with %d tasks from params %s",
            self.name, len(tasks), list(resolved_params.keys()),
        )
        return tasks

    def _resolve_name(self, template: str, params: Dict[str, Any]) -> str:
        """Resolve {param} placeholders in a template string."""
        if not template:
            return template

        def replacer(match: re.Match) -> str:
            key = match.group(1)
            value = params.get(key, match.group(0))
            return str(value)

        return re.sub(r"\{(\w+)\}", replacer, template)

    def clone(self) -> "TaskTemplate":
        """Return a deep copy of this template."""
        return copy.deepcopy(self)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "category": self.category.value,
            "description": self.description,
            "parameters": [p.to_dict() for p in self.parameters],
            "task_specs": [s.to_dict() for s in self.task_specs],
            "tags": sorted(self.tags),
            "metadata": self.metadata,
        }


# ---------------------------------------------------------------------------
# Template library — built-in templates
# ---------------------------------------------------------------------------


class TemplateLibrary:
    """Registry of available task templates.

    Provides lookup by name, category, and tags. Ships with built-in
    templates for common engineering workflows.
    """

    def __init__(self) -> None:
        self._templates: Dict[str, TaskTemplate] = {}
        self._register_builtins()

    def register(self, template: TaskTemplate) -> None:
        """Register a template in the library."""
        self._templates[template.name] = template
        logger.debug("Registered template '%s'", template.name)

    def get(self, name: str) -> Optional[TaskTemplate]:
        return self._templates.get(name)

    def list_names(self) -> List[str]:
        return sorted(self._templates.keys())

    def list_by_category(
        self, category: TemplateCategory
    ) -> List[TaskTemplate]:
        return [
            t for t in self._templates.values()
            if t.category == category
        ]

    def list_by_tag(self, tag: str) -> List[TaskTemplate]:
        return [
            t for t in self._templates.values()
            if tag in t.tags
        ]

    def search(self, query: str) -> List[TaskTemplate]:
        """Search templates by name or description substring."""
        q = query.lower()
        return [
            t for t in self._templates.values()
            if q in t.name.lower() or q in t.description.lower()
        ]

    def count(self) -> int:
        return len(self._templates)

    def _register_builtins(self) -> None:
        """Register all built-in templates."""
        self.register(RESEARCH_TEMPLATE)
        self.register(CODE_REVIEW_TEMPLATE)
        self.register(UNIT_TEST_TEMPLATE)
        self.register(INTEGRATION_TEST_TEMPLATE)
        self.register(DEPLOY_TEMPLATE)
        self.register(DATA_PIPELINE_TEMPLATE)
        self.register(DOCUMENTATION_TEMPLATE)
        self.register(SECURITY_AUDIT_TEMPLATE)
        self.register(MAINTENANCE_TEMPLATE)


# ---------------------------------------------------------------------------
# Built-in templates
# ---------------------------------------------------------------------------

RESEARCH_TEMPLATE = TaskTemplate(
    name="Research",
    category=TemplateCategory.RESEARCH,
    description="Research a topic and produce a report",
    parameters=[
        TemplateParameter(name="topic", description="Research topic"),
        TemplateParameter(
            name="depth",
            description="Research depth",
            param_type="str",
            choices=["quick", "standard", "deep"],
            default="standard",
        ),
    ],
    task_specs=[
        TaskSpec(
            name_template="Gather sources on {topic}",
            description_template="Collect and evaluate sources for {topic}",
            priority=TaskPriority.NORMAL,
            timeout_seconds=300,
        ),
        TaskSpec(
            name_template="Analyze {topic} sources",
            description_template="Analyze collected sources for {topic}",
            priority=TaskPriority.NORMAL,
            dependency_names=["Gather sources on {topic}"],
            timeout_seconds=600,
        ),
        TaskSpec(
            name_template="Draft {topic} report",
            description_template="Write the research report for {topic}",
            priority=TaskPriority.NORMAL,
            dependency_names=["Analyze {topic} sources"],
            timeout_seconds=900,
        ),
        TaskSpec(
            name_template="Review {topic} report",
            description_template="Review and edit the {topic} report",
            priority=TaskPriority.LOW,
            dependency_names=["Draft {topic} report"],
            timeout_seconds=300,
        ),
    ],
    tags={"research", "report"},
)

CODE_REVIEW_TEMPLATE = TaskTemplate(
    name="Code Review",
    category=TemplateCategory.CODE_REVIEW,
    description="Review a pull request with linting, testing, and feedback",
    parameters=[
        TemplateParameter(name="repo", description="Repository name"),
        TemplateParameter(name="pr_number", description="PR number", param_type="int"),
        TemplateParameter(
            name="language",
            description="Primary language",
            param_type="str",
            default="python",
        ),
    ],
    task_specs=[
        TaskSpec(
            name_template="Lint {repo} PR #{pr_number}",
            description_template="Run linter on PR #{pr_number} in {repo}",
            priority=TaskPriority.HIGH,
            timeout_seconds=120,
            max_retries=1,
            tags={"lint", "ci"},
        ),
        TaskSpec(
            name_template="Static analysis {repo} PR #{pr_number}",
            description_template="Run static analysis on PR #{pr_number}",
            priority=TaskPriority.NORMAL,
            timeout_seconds=180,
            tags={"static-analysis"},
        ),
        TaskSpec(
            name_template="Run tests {repo} PR #{pr_number}",
            description_template="Run test suite for PR #{pr_number}",
            priority=TaskPriority.HIGH,
            dependency_names=["Lint {repo} PR #{pr_number}"],
            timeout_seconds=600,
            tags={"tests", "ci"},
        ),
        TaskSpec(
            name_template="Review code {repo} PR #{pr_number}",
            description_template="Manual code review for PR #{pr_number}",
            priority=TaskPriority.NORMAL,
            dependency_names=[
                "Lint {repo} PR #{pr_number}",
                "Static analysis {repo} PR #{pr_number}",
            ],
            timeout_seconds=900,
            tags={"review"},
        ),
        TaskSpec(
            name_template="Merge PR #{pr_number} into {repo}",
            description_template="Merge approved PR into main branch",
            priority=TaskPriority.HIGH,
            dependency_names=[
                "Run tests {repo} PR #{pr_number}",
                "Review code {repo} PR #{pr_number}",
            ],
            timeout_seconds=120,
            tags={"merge"},
        ),
    ],
    tags={"code-review", "ci", "pull-request"},
)

UNIT_TEST_TEMPLATE = TaskTemplate(
    name="Unit Testing",
    category=TemplateCategory.TESTING,
    description="Run unit tests with coverage analysis",
    parameters=[
        TemplateParameter(name="module", description="Module or package to test"),
        TemplateParameter(
            name="coverage_threshold",
            description="Minimum coverage percentage",
            param_type="int",
            default=80,
        ),
    ],
    task_specs=[
        TaskSpec(
            name_template="Run unit tests for {module}",
            description_template="Execute unit test suite for {module}",
            priority=TaskPriority.HIGH,
            timeout_seconds=300,
            tags={"unit-test"},
        ),
        TaskSpec(
            name_template="Coverage report for {module}",
            description_template="Generate coverage report (threshold: {coverage_threshold}%)",
            priority=TaskPriority.NORMAL,
            dependency_names=["Run unit tests for {module}"],
            timeout_seconds=120,
            tags={"coverage"},
        ),
    ],
    tags={"testing", "unit-test", "coverage"},
)

INTEGRATION_TEST_TEMPLATE = TaskTemplate(
    name="Integration Testing",
    category=TemplateCategory.TESTING,
    description="Run integration tests against dependent services",
    parameters=[
        TemplateParameter(name="service", description="Service name"),
        TemplateParameter(
            name="environment",
            description="Target environment",
            param_type="str",
            default="staging",
        ),
    ],
    task_specs=[
        TaskSpec(
            name_template="Setup {service} test environment",
            description_template="Prepare {environment} environment for {service}",
            priority=TaskPriority.HIGH,
            timeout_seconds=300,
            tags={"setup", "environment"},
        ),
        TaskSpec(
            name_template="Run integration tests for {service}",
            description_template="Execute integration test suite for {service} in {environment}",
            priority=TaskPriority.HIGH,
            dependency_names=["Setup {service} test environment"],
            timeout_seconds=600,
            tags={"integration-test"},
        ),
        TaskSpec(
            name_template="Teardown {service} test environment",
            description_template="Clean up {environment} environment after testing",
            priority=TaskPriority.LOW,
            dependency_names=["Run integration tests for {service}"],
            timeout_seconds=120,
            tags={"cleanup"},
        ),
    ],
    tags={"testing", "integration-test"},
)

DEPLOY_TEMPLATE = TaskTemplate(
    name="Deployment",
    category=TemplateCategory.DEPLOYMENT,
    description="Build, test, and deploy an application",
    parameters=[
        TemplateParameter(name="app", description="Application name"),
        TemplateParameter(
            name="target",
            description="Deployment target",
            param_type="str",
            choices=["staging", "production"],
            default="staging",
        ),
        TemplateParameter(
            name="version",
            description="Version to deploy",
            param_type="str",
            default="latest",
        ),
    ],
    task_specs=[
        TaskSpec(
            name_template="Build {app} v{version}",
            description_template="Build {app} version {version}",
            priority=TaskPriority.HIGH,
            timeout_seconds=600,
            max_retries=2,
            tags={"build"},
        ),
        TaskSpec(
            name_template="Test {app} v{version}",
            description_template="Run test suite for {app} v{version}",
            priority=TaskPriority.HIGH,
            dependency_names=["Build {app} v{version}"],
            timeout_seconds=600,
            tags={"test"},
        ),
        TaskSpec(
            name_template="Deploy {app} v{version} to {target}",
            description_template="Deploy {app} v{version} to {target} environment",
            priority=TaskPriority.CRITICAL,
            dependency_names=["Test {app} v{version}"],
            timeout_seconds=300,
            tags={"deploy", "production"},
        ),
        TaskSpec(
            name_template="Verify {app} deployment on {target}",
            description_template="Verify {app} is healthy on {target}",
            priority=TaskPriority.HIGH,
            dependency_names=["Deploy {app} v{version} to {target}"],
            timeout_seconds=120,
            tags={"verify", "health-check"},
        ),
    ],
    tags={"deployment", "ci-cd"},
)

DATA_PIPELINE_TEMPLATE = TaskTemplate(
    name="Data Pipeline",
    category=TemplateCategory.DATA_PROCESSING,
    description="Extract, transform, and load data",
    parameters=[
        TemplateParameter(name="source", description="Data source name"),
        TemplateParameter(name="destination", description="Data destination"),
        TemplateParameter(
            name="format",
            description="Data format",
            param_type="str",
            choices=["csv", "json", "parquet"],
            default="csv",
        ),
    ],
    task_specs=[
        TaskSpec(
            name_template="Extract data from {source}",
            description_template="Pull raw data from {source}",
            priority=TaskPriority.HIGH,
            timeout_seconds=600,
            max_retries=3,
            tags={"extract", "etl"},
        ),
        TaskSpec(
            name_template="Validate {source} data",
            description_template="Validate extracted data quality and schema",
            priority=TaskPriority.NORMAL,
            dependency_names=["Extract data from {source}"],
            timeout_seconds=120,
            tags={"validate"},
        ),
        TaskSpec(
            name_template="Transform {source} data",
            description_template="Apply transformations to {source} data",
            priority=TaskPriority.HIGH,
            dependency_names=["Validate {source} data"],
            timeout_seconds=900,
            tags={"transform"},
        ),
        TaskSpec(
            name_template="Load data to {destination}",
            description_template="Load transformed {format} data to {destination}",
            priority=TaskPriority.HIGH,
            dependency_names=["Transform {source} data"],
            timeout_seconds=300,
            tags={"load"},
        ),
        TaskSpec(
            name_template="Verify {destination} load",
            description_template="Verify data integrity in {destination}",
            priority=TaskPriority.NORMAL,
            dependency_names=["Load data to {destination}"],
            timeout_seconds=120,
            tags={"verify"},
        ),
    ],
    tags={"data", "etl", "pipeline"},
)

DOCUMENTATION_TEMPLATE = TaskTemplate(
    name="Documentation",
    category=TemplateCategory.DOCUMENTATION,
    description="Generate and review documentation for a feature",
    parameters=[
        TemplateParameter(name="feature", description="Feature name"),
        TemplateParameter(
            name="doc_type",
            description="Documentation type",
            param_type="str",
            choices=["api", "user-guide", "technical"],
            default="api",
        ),
    ],
    task_specs=[
        TaskSpec(
            name_template="Draft {doc_type} docs for {feature}",
            description_template="Write initial {doc_type} documentation for {feature}",
            priority=TaskPriority.NORMAL,
            timeout_seconds=600,
            tags={"writing"},
        ),
        TaskSpec(
            name_template="Review {doc_type} docs for {feature}",
            description_template="Review documentation for accuracy and completeness",
            priority=TaskPriority.LOW,
            dependency_names=["Draft {doc_type} docs for {feature}"],
            timeout_seconds=300,
            tags={"review"},
        ),
        TaskSpec(
            name_template="Publish {doc_type} docs for {feature}",
            description_template="Publish final documentation",
            priority=TaskPriority.NORMAL,
            dependency_names=["Review {doc_type} docs for {feature}"],
            timeout_seconds=120,
            tags={"publish"},
        ),
    ],
    tags={"documentation"},
)

SECURITY_AUDIT_TEMPLATE = TaskTemplate(
    name="Security Audit",
    category=TemplateCategory.SECURITY,
    description="Run security scanning and vulnerability assessment",
    parameters=[
        TemplateParameter(name="target", description="Audit target"),
        TemplateParameter(
            name="scope",
            description="Audit scope",
            param_type="str",
            choices=["quick", "full", "compliance"],
            default="full",
        ),
    ],
    task_specs=[
        TaskSpec(
            name_template="SAST scan on {target}",
            description_template="Static application security testing on {target}",
            priority=TaskPriority.HIGH,
            timeout_seconds=600,
            tags={"sast", "security"},
        ),
        TaskSpec(
            name_template="Dependency audit for {target}",
            description_template="Check dependencies for known vulnerabilities",
            priority=TaskPriority.HIGH,
            timeout_seconds=120,
            tags={"dependencies", "security"},
        ),
        TaskSpec(
            name_template="Secret scan on {target}",
            description_template="Scan for hardcoded secrets and credentials",
            priority=TaskPriority.CRITICAL,
            timeout_seconds=180,
            tags={"secrets", "security"},
        ),
        TaskSpec(
            name_template="Security report for {target}",
            description_template="Compile findings into security audit report",
            priority=TaskPriority.NORMAL,
            dependency_names=[
                "SAST scan on {target}",
                "Dependency audit for {target}",
                "Secret scan on {target}",
            ],
            timeout_seconds=300,
            tags={"report"},
        ),
    ],
    tags={"security", "audit"},
)

MAINTENANCE_TEMPLATE = TaskTemplate(
    name="Maintenance",
    category=TemplateCategory.MAINTENANCE,
    description="Routine maintenance tasks for a service",
    parameters=[
        TemplateParameter(name="service", description="Service name"),
    ],
    task_specs=[
        TaskSpec(
            name_template="Update dependencies for {service}",
            description_template="Update package dependencies to latest versions",
            priority=TaskPriority.LOW,
            timeout_seconds=300,
            tags={"dependencies", "maintenance"},
        ),
        TaskSpec(
            name_template="Run health checks for {service}",
            description_template="Verify all health check endpoints",
            priority=TaskPriority.NORMAL,
            timeout_seconds=120,
            tags={"health", "monitoring"},
        ),
        TaskSpec(
            name_template="Rotate logs for {service}",
            description_template="Archive and rotate application logs",
            priority=TaskPriority.LOW,
            timeout_seconds=60,
            tags={"logs", "cleanup"},
        ),
        TaskSpec(
            name_template="Database maintenance for {service}",
            description_template="Run VACUUM, ANALYZE, and index optimization",
            priority=TaskPriority.NORMAL,
            timeout_seconds=600,
            tags={"database", "performance"},
        ),
    ],
    tags={"maintenance", "operations"},
)


# ---------------------------------------------------------------------------
# Factory function
# ---------------------------------------------------------------------------


def create_template(
    name: str,
    category: str = "custom",
    description: str = "",
    task_names: Optional[List[str]] = None,
    **kwargs: Any,
) -> TaskTemplate:
    """Quick factory for creating simple templates without boilerplate."""
    cat = TemplateCategory.CUSTOM
    try:
        cat = TemplateCategory(category)
    except ValueError:
        pass

    specs: List[TaskSpec] = []
    prev_name: Optional[str] = None
    for task_name in (task_names or []):
        deps = [prev_name] if prev_name else []
        specs.append(TaskSpec(name_template=task_name, dependency_names=deps))
        prev_name = task_name

    return TaskTemplate(
        name=name,
        category=cat,
        description=description,
        task_specs=specs,
        **kwargs,
    )


__all__ = [
    "TaskTemplate",
    "TemplateCategory",
    "TemplateLibrary",
    "TaskSpec",
    "TemplateParameter",
    "TemplateValidationResult",
    "create_template",
    "RESEARCH_TEMPLATE",
    "CODE_REVIEW_TEMPLATE",
    "UNIT_TEST_TEMPLATE",
    "INTEGRATION_TEST_TEMPLATE",
    "DEPLOY_TEMPLATE",
    "DATA_PIPELINE_TEMPLATE",
    "DOCUMENTATION_TEMPLATE",
    "SECURITY_AUDIT_TEMPLATE",
    "MAINTENANCE_TEMPLATE",
]
