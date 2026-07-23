"""API validation module.

Provides request validation, schema enforcement, custom validators,
and validation error formatting for incoming API requests.
"""

import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable

logger = logging.getLogger(__name__)


class Severity(str, Enum):
    """Validation error severity levels."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass
class ValidationError:
    """A single validation error."""

    field: str
    message: str
    severity: Severity = Severity.ERROR
    code: str = "VALIDATION_ERROR"
    rejected_value: Any = None
    context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary."""
        result: dict[str, Any] = {
            "field": self.field,
            "message": self.message,
            "severity": self.severity.value,
            "code": self.code,
        }
        if self.rejected_value is not None:
            result["rejected_value"] = str(self.rejected_value)
        if self.context:
            result["context"] = self.context
        return result


@dataclass
class ValidationResult:
    """Result of validation, containing errors and sanitized data."""

    is_valid: bool = True
    errors: list[ValidationError] = field(default_factory=list)
    warnings: list[ValidationError] = field(default_factory=list)
    sanitized_data: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)

    def add_error(
        self,
        field: str,
        message: str,
        code: str = "VALIDATION_ERROR",
        rejected_value: Any = None,
        context: dict[str, Any] | None = None,
    ) -> None:
        """Add a validation error.

        Args:
            field: Field path with the error.
            message: Human-readable error message.
            code: Error code for programmatic handling.
            rejected_value: The value that failed validation.
            context: Additional context.
        """
        self.is_valid = False
        self.errors.append(ValidationError(
            field=field,
            message=message,
            severity=Severity.ERROR,
            code=code,
            rejected_value=rejected_value,
            context=context or {},
        ))

    def add_warning(
        self,
        field: str,
        message: str,
        code: str = "VALIDATION_WARNING",
    ) -> None:
        """Add a validation warning.

        Args:
            field: Field path with the warning.
            message: Warning message.
            code: Warning code.
        """
        self.warnings.append(ValidationError(
            field=field,
            message=message,
            severity=Severity.WARNING,
            code=code,
        ))

    @property
    def error_count(self) -> int:
        return len(self.errors)

    @property
    def warning_count(self) -> int:
        return len(self.warnings)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to dictionary."""
        return {
            "is_valid": self.is_valid,
            "errors": [e.to_dict() for e in self.errors],
            "warnings": [w.to_dict() for w in self.warnings],
            "sanitized_data": self.sanitized_data,
            "metadata": self.metadata,
        }


class FieldValidator:
    """Validates individual fields against rules."""

    def __init__(self, field_path: str) -> None:
        """Initialize field validator.

        Args:
            field_path: Dot-separated field path.
        """
        self.field_path = field_path
        self._rules: list[Callable[[Any, str], list[ValidationError]]] = []

    def required(self, value: Any) -> list[ValidationError]:
        """Check that value is present and not empty."""
        if value is None or (isinstance(value, str) and not value.strip()):
            return [ValidationError(
                field=self.field_path,
                message=f"{self.field_path} is required",
                code="REQUIRED",
                rejected_value=value,
            )]
        return []

    def string(self, value: Any, min_length: int = 0, max_length: int | None = None) -> list[ValidationError]:
        """Validate string field."""
        errors: list[ValidationError] = []
        if not isinstance(value, str):
            errors.append(ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be a string",
                code="TYPE_ERROR",
                rejected_value=type(value).__name__,
            ))
            return errors
        if len(value) < min_length:
            errors.append(ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be at least {min_length} characters",
                code="MIN_LENGTH",
                rejected_value=len(value),
            ))
        if max_length and len(value) > max_length:
            errors.append(ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be at most {max_length} characters",
                code="MAX_LENGTH",
                rejected_value=len(value),
            ))
        return errors

    def integer(
        self, value: Any, min_value: int | None = None, max_value: int | None = None,
    ) -> list[ValidationError]:
        """Validate integer field."""
        errors: list[ValidationError] = []
        if not isinstance(value, int) or isinstance(value, bool):
            errors.append(ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be an integer",
                code="TYPE_ERROR",
                rejected_value=type(value).__name__,
            ))
            return errors
        if min_value is not None and value < min_value:
            errors.append(ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be >= {min_value}",
                code="MIN_VALUE",
                rejected_value=value,
            ))
        if max_value is not None and value > max_value:
            errors.append(ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be <= {max_value}",
                code="MAX_VALUE",
                rejected_value=value,
            ))
        return errors

    def email(self, value: Any) -> list[ValidationError]:
        """Validate email format."""
        if not isinstance(value, str):
            return [ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be a string",
                code="TYPE_ERROR",
            )]
        pattern = r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
        if not re.match(pattern, value):
            return [ValidationError(
                field=self.field_path,
                message=f"{self.field_path} is not a valid email",
                code="INVALID_EMAIL",
                rejected_value=value,
            )]
        return []

    def url(self, value: Any) -> list[ValidationError]:
        """Validate URL format."""
        if not isinstance(value, str):
            return [ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be a string",
                code="TYPE_ERROR",
            )]
        pattern = r"^https?://[^\s]+$"
        if not re.match(pattern, value):
            return [ValidationError(
                field=self.field_path,
                message=f"{self.field_path} is not a valid URL",
                code="INVALID_URL",
                rejected_value=value,
            )]
        return []

    def enum(self, value: Any, allowed: list[Any]) -> list[ValidationError]:
        """Validate value is in allowed set."""
        if value not in allowed:
            return [ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be one of: {', '.join(str(a) for a in allowed)}",
                code="INVALID_ENUM",
                rejected_value=value,
                context={"allowed_values": allowed},
            )]
        return []

    def pattern(self, value: Any, regex: str, label: str = "format") -> list[ValidationError]:
        """Validate value matches regex pattern."""
        if isinstance(value, str) and not re.match(regex, value):
            return [ValidationError(
                field=self.field_path,
                message=f"{self.field_path} does not match required {label}",
                code="PATTERN_MISMATCH",
                rejected_value=value,
            )]
        return []

    def list_of(
        self, value: Any, item_validator: Callable[[Any], list[ValidationError]],
        min_items: int = 0, max_items: int | None = None,
    ) -> list[ValidationError]:
        """Validate a list and its items."""
        errors: list[ValidationError] = []
        if not isinstance(value, list):
            errors.append(ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must be a list",
                code="TYPE_ERROR",
            ))
            return errors
        if len(value) < min_items:
            errors.append(ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must have at least {min_items} items",
                code="MIN_ITEMS",
                rejected_value=len(value),
            ))
        if max_items and len(value) > max_items:
            errors.append(ValidationError(
                field=self.field_path,
                message=f"{self.field_path} must have at most {max_items} items",
                code="MAX_ITEMS",
                rejected_value=len(value),
            ))
        for i, item in enumerate(value):
            item_errors = item_validator(item)
            for err in item_errors:
                err.field = f"{self.field_path}[{i}]"
                errors.append(err)
        return errors


class SchemaValidator:
    """Validates a data payload against a schema definition."""

    def __init__(self, schema: dict[str, Any]) -> None:
        """Initialize schema validator.

        Args:
            schema: Schema definition dict mapping field paths to rules.
        """
        self._schema = schema

    def validate(self, data: dict[str, Any]) -> ValidationResult:
        """Validate data against schema.

        Args:
            data: Input data to validate.

        Returns:
            ValidationResult with errors and sanitized data.
        """
        result = ValidationResult()
        sanitized: dict[str, Any] = {}

        for field_path, rules in self._schema.items():
            value = self._get_nested(data, field_path)
            validator = FieldValidator(field_path)

            if rules.get("required", False) and value is None:
                errors = validator.required(value)
                for err in errors:
                    result.add_error(err.field, err.message, err.code, err.rejected_value)
                continue

            if value is None:
                if "default" in rules:
                    sanitized[field_path] = rules["default"]
                continue

            if "type" in rules:
                type_errors = self._validate_type(field_path, value, rules["type"])
                for err in type_errors:
                    result.add_error(err.field, err.message, err.code, err.rejected_value)
                if type_errors:
                    continue

            if "min_length" in rules or "max_length" in rules:
                errs = validator.string(
                    value,
                    min_length=rules.get("min_length", 0),
                    max_length=rules.get("max_length"),
                )
                for err in errs:
                    result.add_error(err.field, err.message, err.code, err.rejected_value)

            if "min_value" in rules or "max_value" in rules:
                errs = validator.integer(
                    value,
                    min_value=rules.get("min_value"),
                    max_value=rules.get("max_value"),
                )
                for err in errs:
                    result.add_error(err.field, err.message, err.code, err.rejected_value)

            if rules.get("format") == "email":
                errs = validator.email(value)
                for err in errs:
                    result.add_error(err.field, err.message, err.code, err.rejected_value)

            if rules.get("format") == "url":
                errs = validator.url(value)
                for err in errs:
                    result.add_error(err.field, err.message, err.code, err.rejected_value)

            if "enum" in rules:
                errs = validator.enum(value, rules["enum"])
                for err in errs:
                    result.add_error(err.field, err.message, err.code, err.rejected_value)

            if "pattern" in rules:
                errs = validator.pattern(value, rules["pattern"], rules.get("pattern_label", "format"))
                for err in errs:
                    result.add_error(err.field, err.message, err.code, err.rejected_value)

            sanitized[field_path] = value

        result.sanitized_data = sanitized
        return result

    def _validate_type(self, field_path: str, value: Any, expected: str) -> list[ValidationError]:
        """Validate value type."""
        type_map = {
            "string": str,
            "integer": int,
            "float": (int, float),
            "boolean": bool,
            "list": list,
            "dict": dict,
        }
        expected_type = type_map.get(expected)
        if expected_type and not isinstance(value, expected_type):
            return [ValidationError(
                field=field_path,
                message=f"{field_path} must be of type {expected}",
                code="TYPE_ERROR",
                rejected_value=type(value).__name__,
            )]
        return []

    @staticmethod
    def _get_nested(data: dict[str, Any], path: str) -> Any:
        """Get a nested value from a dict using dot notation."""
        parts = path.split(".")
        current = data
        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None
        return current


class APIValidator:
    """High-level API request validator with registered schemas."""

    def __init__(self) -> None:
        """Initialize API validator."""
        self._schemas: dict[str, SchemaValidator] = {}
        self._custom_rules: dict[str, Callable[..., list[ValidationError]]] = {}
        self._stats = {
            "total_validations": 0,
            "passed": 0,
            "failed": 0,
        }
        logger.info("APIValidator initialized")

    def register_schema(self, name: str, schema: dict[str, Any]) -> None:
        """Register a named validation schema.

        Args:
            name: Schema name (e.g., "prompt.create").
            schema: Schema definition.
        """
        self._schemas[name] = SchemaValidator(schema)
        logger.info("Schema registered: %s", name)

    def register_custom_rule(self, name: str, rule_fn: Callable[..., list[ValidationError]]) -> None:
        """Register a custom validation rule.

        Args:
            name: Rule name.
            rule_fn: Validation function.
        """
        self._custom_rules[name] = rule_fn
        logger.info("Custom rule registered: %s", name)

    def validate(self, schema_name: str, data: dict[str, Any]) -> ValidationResult:
        """Validate data against a registered schema.

        Args:
            schema_name: Name of the schema to validate against.
            data: Input data.

        Returns:
            ValidationResult.

        Raises:
            KeyError: If schema not found.
        """
        self._stats["total_validations"] += 1

        if schema_name not in self._schemas:
            result = ValidationResult()
            result.add_error("_schema", f"Schema '{schema_name}' not found", "UNKNOWN_SCHEMA")
            self._stats["failed"] += 1
            return result

        validator = self._schemas[schema_name]
        result = validator.validate(data)

        if result.is_valid:
            self._stats["passed"] += 1
        else:
            self._stats["failed"] += 1

        return result

    def validate_prompt_request(self, data: dict[str, Any]) -> ValidationResult:
        """Validate a prompt creation/execution request.

        Args:
            data: Request data.

        Returns:
            ValidationResult.
        """
        result = ValidationResult()

        if "title" in data:
            v = FieldValidator("title")
            errors = v.string(data["title"], min_length=1, max_length=200)
            for err in errors:
                result.add_error(err.field, err.message, err.code, err.rejected_value)

        if "template" in data:
            v = FieldValidator("template")
            errors = v.string(data["template"], min_length=1, max_length=50000)
            for err in errors:
                result.add_error(err.field, err.message, err.code, err.rejected_value)

        if "variables" in data and not isinstance(data["variables"], dict):
            result.add_error("variables", "variables must be an object", "TYPE_ERROR")

        if "metadata" in data:
            meta = data["metadata"]
            if not isinstance(meta, dict):
                result.add_error("metadata", "metadata must be an object", "TYPE_ERROR")
            else:
                if "tags" in meta:
                    tags = meta["tags"]
                    if not isinstance(tags, list):
                        result.add_error("metadata.tags", "tags must be a list", "TYPE_ERROR")
                    elif len(tags) > 20:
                        result.add_warning("metadata.tags", "More than 20 tags may impact search performance")

        if "options" in data:
            opts = data["options"]
            if "temperature" in opts:
                temp = opts["temperature"]
                if isinstance(temp, (int, float)):
                    if temp < 0 or temp > 2:
                        result.add_error("options.temperature", "temperature must be between 0 and 2", "RANGE_ERROR")
            if "max_tokens" in opts:
                mt = opts["max_tokens"]
                if isinstance(mt, int):
                    if mt < 1 or mt > 128000:
                        result.add_error("options.max_tokens", "max_tokens must be between 1 and 128000", "RANGE_ERROR")

        result.sanitized_data = data
        return result

    def validate_graph_request(self, data: dict[str, Any]) -> ValidationResult:
        """Validate a graph creation/execution request.

        Args:
            data: Request data.

        Returns:
            ValidationResult.
        """
        result = ValidationResult()

        if "name" not in data:
            result.add_error("name", "Graph name is required", "REQUIRED")
        else:
            v = FieldValidator("name")
            errors = v.string(data["name"], min_length=1, max_length=200)
            for err in errors:
                result.add_error(err.field, err.message, err.code, err.rejected_value)

        if "nodes" not in data:
            result.add_error("nodes", "nodes is required", "REQUIRED")
        elif not isinstance(data["nodes"], list):
            result.add_error("nodes", "nodes must be a list", "TYPE_ERROR")
        elif len(data["nodes"]) == 0:
            result.add_error("nodes", "Graph must have at least one node", "MIN_ITEMS")
        elif len(data["nodes"]) > 100:
            result.add_error("nodes", "Graph cannot have more than 100 nodes", "MAX_ITEMS")
        else:
            node_ids: set[str] = set()
            for i, node in enumerate(data["nodes"]):
                node_id = node.get("id", f"node_{i}")
                if not isinstance(node, dict):
                    result.add_error(f"nodes[{i}]", "Node must be an object", "TYPE_ERROR")
                    continue
                if "id" not in node:
                    result.add_error(f"nodes[{i}].id", "Node id is required", "REQUIRED")
                elif node_id in node_ids:
                    result.add_error(f"nodes[{i}].id", f"Duplicate node id: {node_id}", "DUPLICATE")
                else:
                    node_ids.add(node_id)
                if "type" not in node:
                    result.add_error(f"nodes[{i}].type", "Node type is required", "REQUIRED")

        if "edges" in data and isinstance(data["edges"], list):
            for i, edge in enumerate(data["edges"]):
                if not isinstance(edge, dict):
                    result.add_error(f"edges[{i}]", "Edge must be an object", "TYPE_ERROR")
                    continue
                if "source" not in edge:
                    result.add_error(f"edges[{i}].source", "source is required", "REQUIRED")
                if "target" not in edge:
                    result.add_error(f"edges[{i}].target", "target is required", "REQUIRED")

        result.sanitized_data = data
        return result

    def validate_pagination(self, params: dict[str, Any]) -> ValidationResult:
        """Validate pagination parameters.

        Args:
            params: Query parameters.

        Returns:
            ValidationResult with sanitized pagination values.
        """
        result = ValidationResult()
        sanitized: dict[str, Any] = {}

        limit = params.get("limit", 20)
        if isinstance(limit, str):
            try:
                limit = int(limit)
            except ValueError:
                result.add_error("limit", "limit must be an integer", "TYPE_ERROR")
                limit = 20

        if isinstance(limit, int):
            if limit < 1:
                limit = 1
                result.add_warning("limit", "limit clamped to minimum 1")
            elif limit > 100:
                limit = 100
                result.add_warning("limit", "limit clamped to maximum 100")

        sanitized["limit"] = limit

        cursor = params.get("cursor")
        if cursor is not None and not isinstance(cursor, str):
            result.add_error("cursor", "cursor must be a string", "TYPE_ERROR")
        else:
            sanitized["cursor"] = cursor

        result.sanitized_data = sanitized
        return result

    @property
    def stats(self) -> dict[str, int]:
        """Validation statistics."""
        return {**self._stats}

    def format_error_response(self, result: ValidationResult, request_id: str | None = None) -> dict[str, Any]:
        """Format a validation result into an API error response.

        Args:
            result: ValidationResult with errors.
            request_id: Optional request ID.

        Returns:
            Formatted error response dict.
        """
        return {
            "status": "error",
            "error": {
                "code": "VALIDATION_ERROR",
                "message": f"Request validation failed with {result.error_count} error(s)",
                "details": [e.to_dict() for e in result.errors],
                "request_id": request_id or str(uuid.uuid4()),
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
        }
