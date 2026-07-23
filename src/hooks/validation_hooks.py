"""
Validation hook collection for the Multi-Agent Engineering System.

Provides comprehensive input/output validation hooks: schema validation,
type checking, custom rule validation, and content sanitization.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Pattern,
    Set,
    Tuple,
    Type,
    Union,
)

from .base import (
    BaseHook,
    HookContext,
    HookPriority,
    HookResult,
    LifecycleEvent,
)

logger = logging.getLogger(__name__)


@dataclass
class ValidationRule:
    """A single validation rule definition."""

    name: str
    field_path: str
    rule_type: str
    params: Dict[str, Any] = field(default_factory=dict)
    message: str = ""
    severity: str = "error"


@dataclass
class ValidationResult:
    """Aggregated result of multiple validation checks."""

    valid: bool = True
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    field_errors: Dict[str, List[str]] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)


class SchemaValidatorHook(BaseHook[Dict[str, Any]]):
    """Validates data against a JSON-schema-like specification.

    Checks required fields, types, nested structures, enum values,
    and custom constraints. Supports dot-notation for nested paths.
    """

    def __init__(
        self,
        schema: Optional[Dict[str, Any]] = None,
        strict_mode: bool = False,
        allow_extra_fields: bool = True,
        custom_validators: Optional[Dict[str, Callable[[Any], Optional[str]]]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="SchemaValidator", priority=priority)
        self._schema = schema or {}
        self._strict_mode = strict_mode
        self._allow_extra_fields = allow_extra_fields
        self._custom_validators = custom_validators or {}
        self._validation_count: int = 0
        self._error_count: int = 0
        self._field_error_counts: Dict[str, int] = defaultdict(int)

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _resolve_path(self, data: Dict[str, Any], path: str) -> Tuple[bool, Any]:
        """Resolve a dot-notation path in the data dictionary.

        Args:
            data: The data dictionary to search.
            path: Dot-notation path like 'config.model.name'.

        Returns:
            Tuple of (found, value).
        """
        parts = path.split(".")
        current = data
        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            elif isinstance(current, list):
                try:
                    idx = int(part)
                    current = current[idx]
                except (ValueError, IndexError):
                    return False, None
            else:
                return False, None
        return True, current

    def _validate_required(
        self, data: Dict[str, Any], fields: List[str]
    ) -> List[str]:
        """Validate that required fields are present."""
        errors = []
        for field_name in fields:
            found, _ = self._resolve_path(data, field_name)
            if not found:
                errors.append(f"Missing required field: {field_name}")
                self._field_error_counts[field_name] += 1
        return errors

    def _validate_type(
        self, data: Dict[str, Any], field_path: str, expected_type: str
    ) -> Optional[str]:
        """Validate the type of a field."""
        found, value = self._resolve_path(data, field_path)
        if not found:
            return None

        type_map: Dict[str, Tuple[Type, ...]] = {
            "string": (str,),
            "integer": (int,),
            "number": (int, float),
            "boolean": (bool,),
            "list": (list,),
            "dict": (dict,),
            "null": (type(None),),
        }

        expected_types = type_map.get(expected_type)
        if expected_types and not isinstance(value, expected_types):
            return f"Field '{field_path}' must be {expected_type}, got {type(value).__name__}"
        return None

    def _validate_enum(
        self, data: Dict[str, Any], field_path: str, allowed_values: List[Any]
    ) -> Optional[str]:
        """Validate that a field value is in the allowed set."""
        found, value = self._resolve_path(data, field_path)
        if not found:
            return None
        if value not in allowed_values:
            return (
                f"Field '{field_path}' value '{value}' "
                f"not in allowed values: {allowed_values}"
            )
        return None

    def _validate_range(
        self,
        data: Dict[str, Any],
        field_path: str,
        min_val: Optional[Any] = None,
        max_val: Optional[Any] = None,
    ) -> Optional[str]:
        """Validate that a numeric field is within range."""
        found, value = self._resolve_path(data, field_path)
        if not found:
            return None
        if not isinstance(value, (int, float)):
            return None
        if min_val is not None and value < min_val:
            return f"Field '{field_path}' value {value} < minimum {min_val}"
        if max_val is not None and value > max_val:
            return f"Field '{field_path}' value {value} > maximum {max_val}"
        return None

    def _validate_pattern(
        self, data: Dict[str, Any], field_path: str, pattern: str
    ) -> Optional[str]:
        """Validate that a string field matches a regex pattern."""
        found, value = self._resolve_path(data, field_path)
        if not found:
            return None
        if not isinstance(value, str):
            return None
        if not re.search(pattern, value):
            return f"Field '{field_path}' does not match pattern: {pattern}"
        return None

    def _validate_length(
        self,
        data: Dict[str, Any],
        field_path: str,
        min_length: Optional[int] = None,
        max_length: Optional[int] = None,
    ) -> Optional[str]:
        """Validate the length of a string or list field."""
        found, value = self._resolve_path(data, field_path)
        if not found:
            return None
        if not hasattr(value, "__len__"):
            return None
        length = len(value)
        if min_length is not None and length < min_length:
            return f"Field '{field_path}' length {length} < minimum {min_length}"
        if max_length is not None and length > max_length:
            return f"Field '{field_path}' length {length} > maximum {max_length}"
        return None

    def _validate_custom(
        self, data: Dict[str, Any], field_path: str, validator_name: str
    ) -> Optional[str]:
        """Run a custom validator on a field."""
        validator = self._custom_validators.get(validator_name)
        if not validator:
            return None
        found, value = self._resolve_path(data, field_path)
        if not found:
            return None
        try:
            return validator(value)
        except Exception as exc:
            return f"Custom validator '{validator_name}' failed: {exc}"

    def _validate_field(
        self, data: Dict[str, Any], field_path: str, spec: Dict[str, Any]
    ) -> List[str]:
        """Validate a single field against its specification."""
        errors = []

        if "type" in spec:
            err = self._validate_type(data, field_path, spec["type"])
            if err:
                errors.append(err)

        if "enum" in spec:
            err = self._validate_enum(data, field_path, spec["enum"])
            if err:
                errors.append(err)

        if "min" in spec or "max" in spec:
            err = self._validate_range(
                data, field_path,
                min_val=spec.get("min"),
                max_val=spec.get("max"),
            )
            if err:
                errors.append(err)

        if "pattern" in spec:
            err = self._validate_pattern(data, field_path, spec["pattern"])
            if err:
                errors.append(err)

        if "min_length" in spec or "max_length" in spec:
            err = self._validate_length(
                data, field_path,
                min_length=spec.get("min_length"),
                max_length=spec.get("max_length"),
            )
            if err:
                errors.append(err)

        if "validator" in spec:
            err = self._validate_custom(data, field_path, spec["validator"])
            if err:
                errors.append(err)

        return errors

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Validate data against the configured schema."""
        errors: List[str] = []

        required_fields = self._schema.get("required", [])
        errors.extend(self._validate_required(data, required_fields))

        fields_spec = self._schema.get("fields", {})
        for field_path, spec in fields_spec.items():
            errors.extend(self._validate_field(data, field_path, spec))

        self._validation_count += 1

        if errors:
            self._error_count += 1
            return HookResult.fail(
                f"Schema validation failed: {len(errors)} error(s)",
                validation_errors=errors,
            )

        return HookResult.ok(data=data, schema_validated=True)

    @property
    def validation_stats(self) -> Dict[str, Any]:
        """Validation statistics."""
        return {
            "total_validations": self._validation_count,
            "errors": self._error_count,
            "success_rate": (
                (self._validation_count - self._error_count)
                / max(1, self._validation_count)
            ),
            "field_error_counts": dict(self._field_error_counts),
        }


class TypeValidatorHook(BaseHook[Dict[str, Any]]):
    """Validates field types using Python type annotations.

    Supports basic types, optional types, and custom type checkers.
    """

    def __init__(
        self,
        type_map: Optional[Dict[str, Union[Type, Tuple[Type, ...]]]] = None,
        optional_fields: Optional[Set[str]] = None,
        coerce_types: bool = False,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="TypeValidator", priority=priority)
        self._type_map = type_map or {}
        self._optional_fields = optional_fields or set()
        self._coerce_types = coerce_types
        self._type_errors: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _coerce_value(self, value: Any, target_type: Type) -> Any:
        """Attempt to coerce a value to the target type."""
        try:
            if target_type is bool:
                if isinstance(value, str):
                    return value.lower() in ("true", "1", "yes")
                return bool(value)
            return target_type(value)
        except (ValueError, TypeError):
            return value

    def _validate_field_type(
        self, data: Dict[str, Any], field_path: str, expected: Union[Type, Tuple[Type, ...]]
    ) -> Optional[str]:
        """Validate the type of a single field."""
        parts = field_path.split(".")
        current = data
        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return None

        if current is None and field_path in self._optional_fields:
            return None

        if not isinstance(current, expected):
            return (
                f"Field '{field_path}' expected {expected}, "
                f"got {type(current).__name__}"
            )
        return None

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Validate all configured field types."""
        errors: List[str] = []

        for field_path, expected_type in self._type_map.items():
            if field_path in self._optional_fields and field_path not in data:
                continue

            err = self._validate_field_type(data, field_path, expected_type)
            if err:
                if self._coerce_types:
                    parts = field_path.split(".")
                    current = data
                    for part in parts[:-1]:
                        current = current.get(part, {})
                    if parts[-1] in current:
                        coerced = self._coerce_value(
                            current[parts[-1]], expected_type
                        )
                        current[parts[-1]] = coerced
                        continue
                errors.append(err)
                self._type_errors += 1

        if errors:
            return HookResult.fail(
                f"Type validation failed: {'; '.join(errors)}",
                type_errors=errors,
            )

        return HookResult.ok(data=data, type_validated=True)

    @property
    def validation_stats(self) -> Dict[str, Any]:
        """Type validation statistics."""
        return {
            "configured_fields": len(self._type_map),
            "optional_fields": len(self._optional_fields),
            "type_errors": self._type_errors,
        }


class InputValidatorHook(BaseHook[Dict[str, Any]]):
    """Comprehensive input validation with configurable rules.

    Combines field presence checks, length limits, pattern matching,
    custom predicates, and content sanitization.
    """

    def __init__(
        self,
        required_fields: Optional[List[str]] = None,
        optional_fields: Optional[List[str]] = None,
        max_lengths: Optional[Dict[str, int]] = None,
        min_lengths: Optional[Dict[str, int]] = None,
        patterns: Optional[Dict[str, str]] = None,
        predicates: Optional[Dict[str, Callable[[Any], bool]]] = None,
        blocked_values: Optional[Dict[str, Set[Any]]] = None,
        sanitizers: Optional[Dict[str, Callable[[Any], Any]]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="InputValidator", priority=priority)
        self._required_fields = required_fields or []
        self._optional_fields = optional_fields or []
        self._max_lengths = max_lengths or {}
        self._min_lengths = min_lengths or {}
        self._patterns = patterns or {}
        self._predicates = predicates or {}
        self._blocked_values = blocked_values or {}
        self._sanitizers = sanitizers or {}
        self._validation_count: int = 0
        self._error_count: int = 0
        self._field_errors: Dict[str, int] = defaultdict(int)

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def _check_required(self, data: Dict[str, Any]) -> List[str]:
        """Check for missing required fields."""
        errors = []
        for field_name in self._required_fields:
            if field_name not in data or data[field_name] is None:
                errors.append(f"Required field missing: {field_name}")
                self._field_errors[field_name] += 1
        return errors

    def _check_lengths(self, data: Dict[str, Any]) -> List[str]:
        """Check field length constraints."""
        errors = []
        for field_name, max_len in self._max_lengths.items():
            if field_name in data and isinstance(data[field_name], (str, list)):
                if len(data[field_name]) > max_len:
                    errors.append(
                        f"Field '{field_name}' exceeds max length "
                        f"{len(data[field_name])} > {max_len}"
                    )
        for field_name, min_len in self._min_lengths.items():
            if field_name in data and isinstance(data[field_name], (str, list)):
                if len(data[field_name]) < min_len:
                    errors.append(
                        f"Field '{field_name}' below min length "
                        f"{len(data[field_name])} < {min_len}"
                    )
        return errors

    def _check_patterns(self, data: Dict[str, Any]) -> List[str]:
        """Check field values against regex patterns."""
        errors = []
        for field_name, pattern in self._patterns.items():
            if field_name in data and isinstance(data[field_name], str):
                if not re.search(pattern, data[field_name]):
                    errors.append(
                        f"Field '{field_name}' does not match pattern: {pattern}"
                    )
        return errors

    def _check_predicates(self, data: Dict[str, Any]) -> List[str]:
        """Check fields against custom predicate functions."""
        errors = []
        for field_name, predicate in self._predicates.items():
            if field_name in data:
                try:
                    if not predicate(data[field_name]):
                        errors.append(f"Field '{field_name}' failed custom validation")
                except Exception as exc:
                    errors.append(f"Predicate for '{field_name}' raised: {exc}")
        return errors

    def _check_blocked(self, data: Dict[str, Any]) -> List[str]:
        """Check for blocked field values."""
        errors = []
        for field_name, blocked in self._blocked_values.items():
            if field_name in data and data[field_name] in blocked:
                errors.append(
                    f"Field '{field_name}' contains blocked value"
                )
        return errors

    def _apply_sanitizers(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """Apply sanitization functions to fields."""
        sanitized = dict(data)
        for field_name, sanitizer in self._sanitizers.items():
            if field_name in sanitized:
                try:
                    sanitized[field_name] = sanitizer(sanitized[field_name])
                except Exception as exc:
                    self._logger.warning(
                        "Sanitizer for '%s' failed: %s", field_name, exc
                    )
        return sanitized

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Validate input data."""
        errors: List[str] = []
        errors.extend(self._check_required(data))
        errors.extend(self._check_lengths(data))
        errors.extend(self._check_patterns(data))
        errors.extend(self._check_predicates(data))
        errors.extend(self._check_blocked(data))

        self._validation_count += 1

        if errors:
            self._error_count += 1
            return HookResult.fail(
                f"Input validation failed: {len(errors)} error(s)",
                validation_errors=errors,
            )

        sanitized = self._apply_sanitizers(data)
        modified = sanitized != data

        return HookResult.ok(data=sanitized, modified=modified)

    @property
    def validation_stats(self) -> Dict[str, Any]:
        """Input validation statistics."""
        return {
            "total_validations": self._validation_count,
            "errors": self._error_count,
            "success_rate": (
                (self._validation_count - self._error_count)
                / max(1, self._validation_count)
            ),
            "field_errors": dict(self._field_errors),
        }


class OutputValidatorHook(BaseHook[Dict[str, Any]]):
    """Validates API response data for correctness and completeness.

    Checks structure, content quality, field presence, and
    consistency constraints on output data.
    """

    def __init__(
        self,
        required_fields: Optional[List[str]] = None,
        max_response_length: int = 1000000,
        min_response_length: int = 1,
        validate_json: bool = False,
        content_patterns: Optional[List[Tuple[str, Pattern[str]]]] = None,
        consistency_checks: Optional[List[Callable[[Dict[str, Any]], List[str]]]] = None,
        priority: HookPriority = HookPriority.HIGH,
    ) -> None:
        super().__init__(name="OutputValidator", priority=priority)
        self._required_fields = required_fields or ["content"]
        self._max_response_length = max_response_length
        self._min_response_length = min_response_length
        self._validate_json = validate_json
        self._content_patterns = content_patterns or []
        self._consistency_checks = consistency_checks or []
        self._validation_count: int = 0
        self._error_count: int = 0

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.POST_CALL

    def _validate_structure(self, data: Dict[str, Any]) -> List[str]:
        """Validate response structure."""
        errors = []
        for field_name in self._required_fields:
            if field_name not in data:
                errors.append(f"Missing required response field: {field_name}")
        return errors

    def _validate_content_length(self, data: Dict[str, Any]) -> List[str]:
        """Validate content length bounds."""
        errors = []
        content = data.get("content", "")
        if isinstance(content, str):
            if len(content) > self._max_response_length:
                errors.append(
                    f"Response too long: {len(content)} > {self._max_response_length}"
                )
            if len(content) < self._min_response_length:
                errors.append(
                    f"Response too short: {len(content)} < {self._min_response_length}"
                )
        return errors

    def _validate_json_content(self, data: Dict[str, Any]) -> List[str]:
        """Validate JSON content if required."""
        errors = []
        if self._validate_json:
            content = data.get("content", "")
            if isinstance(content, str):
                try:
                    json.loads(content)
                except json.JSONDecodeError as exc:
                    errors.append(f"Invalid JSON in response: {exc}")
        return errors

    def _validate_patterns(self, data: Dict[str, Any]) -> List[str]:
        """Validate content against required patterns."""
        errors = []
        content = data.get("content", "")
        if isinstance(content, str):
            for name, pattern in self._content_patterns:
                if not pattern.search(content):
                    errors.append(f"Response missing required pattern: {name}")
        return errors

    def _run_consistency_checks(self, data: Dict[str, Any]) -> List[str]:
        """Run custom consistency checks."""
        errors = []
        for check in self._consistency_checks:
            try:
                check_errors = check(data)
                errors.extend(check_errors)
            except Exception as exc:
                errors.append(f"Consistency check failed: {exc}")
        return errors

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Validate the output data."""
        errors: List[str] = []
        errors.extend(self._validate_structure(data))
        errors.extend(self._validate_content_length(data))
        errors.extend(self._validate_json_content(data))
        errors.extend(self._validate_patterns(data))
        errors.extend(self._run_consistency_checks(data))

        self._validation_count += 1

        if errors:
            self._error_count += 1
            return HookResult.fail(
                f"Output validation failed: {len(errors)} error(s)",
                validation_errors=errors,
            )

        return HookResult.ok(data=data, output_validated=True)

    @property
    def validation_stats(self) -> Dict[str, Any]:
        """Output validation statistics."""
        total = self._validation_count
        return {
            "total_validations": total,
            "errors": self._error_count,
            "success_rate": (
                (total - self._error_count) / max(1, total)
            ),
        }


class CustomRuleValidator(BaseHook[Dict[str, Any]]):
    """Validates data using a list of configurable validation rules.

    Rules are defined as ValidationRule dataclass instances and can
    cover presence, type, range, pattern, enum, and custom checks.
    """

    def __init__(
        self,
        rules: Optional[List[ValidationRule]] = None,
        stop_on_first_error: bool = False,
        priority: HookPriority = HookPriority.NORMAL,
    ) -> None:
        super().__init__(name="CustomRuleValidator", priority=priority)
        self._rules = rules or []
        self._stop_on_first = stop_on_first_error
        self._rule_stats: Dict[str, Dict[str, int]] = defaultdict(
            lambda: {"passes": 0, "failures": 0}
        )

    @property
    def event(self) -> LifecycleEvent:
        return LifecycleEvent.PRE_CALL

    def add_rule(self, rule: ValidationRule) -> None:
        """Add a validation rule."""
        self._rules.append(rule)

    def remove_rule(self, name: str) -> bool:
        """Remove a rule by name."""
        for i, rule in enumerate(self._rules):
            if rule.name == name:
                self._rules.pop(i)
                return True
        return False

    def _resolve_field(self, data: Dict[str, Any], path: str) -> Tuple[bool, Any]:
        """Resolve a field path in the data."""
        parts = path.split(".")
        current = data
        for part in parts:
            if isinstance(current, dict) and part in current:
                current = current[part]
            else:
                return False, None
        return True, current

    def _apply_rule(
        self, data: Dict[str, Any], rule: ValidationRule
    ) -> Optional[str]:
        """Apply a single validation rule. Returns error message or None."""
        found, value = self._resolve_field(data, rule.field_path)

        if rule.rule_type == "required":
            if not found or value is None:
                return rule.message or f"Required field missing: {rule.field_path}"

        elif rule.rule_type == "type":
            if found and value is not None:
                type_name = rule.params.get("type", "string")
                type_map = {
                    "string": str,
                    "integer": int,
                    "number": (int, float),
                    "boolean": bool,
                    "list": list,
                    "dict": dict,
                }
                expected = type_map.get(type_name)
                if expected and not isinstance(value, expected):
                    return (
                        rule.message
                        or f"Field '{rule.field_path}' must be {type_name}"
                    )

        elif rule.rule_type == "range":
            if found and isinstance(value, (int, float)):
                min_val = rule.params.get("min")
                max_val = rule.params.get("max")
                if min_val is not None and value < min_val:
                    return rule.message or f"Value {value} < minimum {min_val}"
                if max_val is not None and value > max_val:
                    return rule.message or f"Value {value} > maximum {max_val}"

        elif rule.rule_type == "enum":
            if found:
                allowed = rule.params.get("values", [])
                if value not in allowed:
                    return (
                        rule.message
                        or f"Value '{value}' not in allowed: {allowed}"
                    )

        elif rule.rule_type == "pattern":
            if found and isinstance(value, str):
                pattern = rule.params.get("pattern", "")
                if not re.search(pattern, value):
                    return rule.message or f"Does not match pattern: {pattern}"

        elif rule.rule_type == "length":
            if found and hasattr(value, "__len__":
                min_len = rule.params.get("min")
                max_len = rule.params.get("max")
                length = len(value)
                if min_len is not None and length < min_len:
                    return rule.message or f"Length {length} < minimum {min_len}"
                if max_len is not None and length > max_len:
                    return rule.message or f"Length {length} > maximum {max_len}"

        elif rule.rule_type == "custom":
            func = rule.params.get("func")
            if callable(func) and found:
                try:
                    result = func(value)
                    if result is not None:
                        return rule.message or str(result)
                except Exception as exc:
                    return rule.message or f"Custom rule failed: {exc}"

        return None

    def before(self, context: HookContext, data: Dict[str, Any]) -> HookResult:
        """Apply all validation rules."""
        errors: List[str] = []

        for rule in self._rules:
            error = self._apply_rule(data, rule)
            if error:
                errors.append(f"[{rule.name}] {error}")
                self._rule_stats[rule.name]["failures"] += 1
                if self._stop_on_first:
                    break
            else:
                self._rule_stats[rule.name]["passes"] += 1

        if errors:
            return HookResult.fail(
                f"Rule validation failed: {len(errors)} error(s)",
                validation_errors=errors,
            )

        return HookResult.ok(data=data, rules_validated=True)

    @property
    def rule_stats(self) -> Dict[str, Any]:
        """Per-rule statistics."""
        return {
            "total_rules": len(self._rules),
            "rule_results": dict(self._rule_stats),
        }
