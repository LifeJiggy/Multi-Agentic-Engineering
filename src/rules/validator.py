"""
Input and output validation for the Multi-Agent Engineering System.

Provides schema-based validation (JSON Schema-style), type checking, format
validation, and composable validators. Both synchronous and async interfaces
are supported.

Usage:
    validator = InputValidator()
    validator.add_schema("prompt", {"type": "string", "minLength": 1, "maxLength": 8192})
    result = validator.validate({"prompt": "hello world"})
"""

from __future__ import annotations

import asyncio
import copy
import datetime
import json
import logging
import math
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import (
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    Union,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ValidationErrorType(Enum):
    """Categories of validation errors."""
    TYPE_MISMATCH = "type_mismatch"
    MISSING_FIELD = "missing_field"
    VALUE_OUT_OF_RANGE = "value_out_of_range"
    FORMAT_INVALID = "format_invalid"
    PATTERN_MISMATCH = "pattern_mismatch"
    LENGTH_VIOLATION = "length_violation"
    ENUM_VIOLATION = "enum_violation"
    CUSTOM_FAILED = "custom_failed"
    REQUIRED_MISSING = "required_missing"
    DEPENDENCY_MISSING = "dependency_missing"
    SCHEMA_ERROR = "schema_error"


class Severity(Enum):
    """How serious a validation error is."""
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"
    CRITICAL = "critical"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ValidationError:
    """Single validation error."""
    error_type: ValidationErrorType
    path: str
    message: str
    severity: Severity = Severity.ERROR
    expected: Optional[Any] = None
    actual: Optional[Any] = None
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "error_type": self.error_type.value,
            "path": self.path,
            "message": self.message,
            "severity": self.severity.value,
            "expected": self.expected,
            "actual": self.actual,
            "details": self.details,
        }


@dataclass
class ValidationResult:
    """Aggregated result of a validation pass."""
    valid: bool = True
    errors: List[ValidationError] = field(default_factory=list)
    warnings: List[ValidationError] = field(default_factory=list)
    sanitized_data: Optional[Dict[str, Any]] = None
    duration_ms: float = 0.0
    timestamp: float = field(default_factory=time.time)

    def add_error(self, error: ValidationError) -> None:
        if error.severity in (Severity.WARNING, Severity.INFO):
            self.warnings.append(error)
        else:
            self.errors.append(error)
            self.valid = False

    def merge(self, other: ValidationResult) -> None:
        self.errors.extend(other.errors)
        self.warnings.extend(other.warnings)
        if not other.valid:
            self.valid = False

    @property
    def error_count(self) -> int:
        return len(self.errors)

    @property
    def warning_count(self) -> int:
        return len(self.warnings)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "errors": [e.to_dict() for e in self.errors],
            "warnings": [e.to_dict() for e in self.warnings],
            "duration_ms": round(self.duration_ms, 3),
        }

    def raise_if_invalid(self) -> None:
        if not self.valid:
            raise ValidationException(self)


class ValidationException(Exception):
    """Raised when validation fails and strict mode is on."""

    def __init__(self, result: ValidationResult) -> None:
        self.result = result
        messages = "; ".join(e.message for e in result.errors)
        super().__init__(f"Validation failed with {result.error_count} errors: {messages}")


# ---------------------------------------------------------------------------
# Schema definitions
# ---------------------------------------------------------------------------

@dataclass
class FieldSchema:
    """Schema definition for a single field."""
    name: str
    type: Optional[str] = None  # str, int, float, bool, list, dict, null, any
    required: bool = True
    nullable: bool = False
    default: Any = None
    minimum: Optional[float] = None
    maximum: Optional[float] = None
    exclusive_minimum: Optional[float] = None
    exclusive_maximum: Optional[float] = None
    min_length: Optional[int] = None
    max_length: Optional[int] = None
    pattern: Optional[str] = None
    enum: Optional[List[Any]] = None
    format: Optional[str] = None  # email, url, uuid, date, datetime, ipv4, ipv6
    items: Optional[Dict[str, Any]] = None  # for array items
    properties: Optional[Dict[str, Any]] = None  # for nested objects
    custom_validator: Optional[Callable[[Any], Tuple[bool, str]]] = None
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {"name": self.name, "required": self.required}
        if self.type:
            d["type"] = self.type
        if self.nullable:
            d["nullable"] = True
        if self.minimum is not None:
            d["minimum"] = self.minimum
        if self.maximum is not None:
            d["maximum"] = self.maximum
        if self.min_length is not None:
            d["minLength"] = self.min_length
        if self.max_length is not None:
            d["maxLength"] = self.max_length
        if self.pattern:
            d["pattern"] = self.pattern
        if self.enum:
            d["enum"] = self.enum
        if self.format:
            d["format"] = self.format
        return d


@dataclass
class SchemaDefinition:
    """Complete schema for a data structure."""
    name: str
    fields: Dict[str, FieldSchema] = field(default_factory=dict)
    additional_properties: bool = True
    description: str = ""

    def add_field(self, field_schema: FieldSchema) -> None:
        self.fields[field_schema.name] = field_schema

    def get_field(self, name: str) -> Optional[FieldSchema]:
        return self.fields.get(name)


# ---------------------------------------------------------------------------
# Format validators
# ---------------------------------------------------------------------------

class FormatValidators:
    """Built-in format validators for common patterns."""

    EMAIL_RE = re.compile(
        r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"
    )
    URL_RE = re.compile(
        r"^https?://[^\s/$.?#].[^\s]*$", re.IGNORECASE
    )
    UUID_RE = re.compile(
        r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
        r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
    )
    DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    DATETIME_RE = re.compile(
        r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}"
    )
    IPV4_RE = re.compile(
        r"^(\d{1,3}\.){3}\d{1,3}$"
    )
    IPV6_RE = re.compile(
        r"^([0-9a-fA-F]{0,4}:){2,7}[0-9a-fA-F]{0,4}$"
    )
    PHONE_RE = re.compile(
        r"^\+?[1-9]\d{6,14}$"
    )
    CREDIT_CARD_RE = re.compile(
        r"^\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}$"
    )

    @classmethod
    def validate(cls, format_name: str, value: Any) -> Tuple[bool, str]:
        validators = {
            "email": cls._validate_email,
            "url": cls._validate_url,
            "uuid": cls._validate_uuid,
            "date": cls._validate_date,
            "datetime": cls._validate_datetime,
            "ipv4": cls._validate_ipv4,
            "ipv6": cls._validate_ipv6,
            "phone": cls._validate_phone,
            "credit_card": cls._validate_credit_card,
        }
        validator = validators.get(format_name)
        if validator is None:
            return True, f"Unknown format '{format_name}'"
        return validator(str(value))

    @classmethod
    def _validate_email(cls, value: str) -> Tuple[bool, str]:
        if cls.EMAIL_RE.match(value):
            return True, ""
        return False, f"Invalid email: {value}"

    @classmethod
    def _validate_url(cls, value: str) -> Tuple[bool, str]:
        if cls.URL_RE.match(value):
            return True, ""
        return False, f"Invalid URL: {value}"

    @classmethod
    def _validate_uuid(cls, value: str) -> Tuple[bool, str]:
        if cls.UUID_RE.match(value):
            return True, ""
        return False, f"Invalid UUID: {value}"

    @classmethod
    def _validate_date(cls, value: str) -> Tuple[bool, str]:
        if cls.DATE_RE.match(value):
            try:
                datetime.datetime.strptime(value, "%Y-%m-%d")
                return True, ""
            except ValueError:
                pass
        return False, f"Invalid date (expected YYYY-MM-DD): {value}"

    @classmethod
    def _validate_datetime(cls, value: str) -> Tuple[bool, str]:
        if cls.DATETIME_RE.match(value):
            for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"):
                try:
                    datetime.datetime.strptime(value, fmt)
                    return True, ""
                except ValueError:
                    continue
        return False, f"Invalid datetime: {value}"

    @classmethod
    def _validate_ipv4(cls, value: str) -> Tuple[bool, str]:
        if cls.IPV4_RE.match(value):
            parts = value.split(".")
            if all(0 <= int(p) <= 255 for p in parts):
                return True, ""
        return False, f"Invalid IPv4: {value}"

    @classmethod
    def _validate_ipv6(cls, value: str) -> Tuple[bool, str]:
        if cls.IPV6_RE.match(value):
            return True, ""
        return False, f"Invalid IPv6: {value}"

    @classmethod
    def _validate_phone(cls, value: str) -> Tuple[bool, str]:
        cleaned = re.sub(r"[\s\-()]", "", value)
        if cls.PHONE_RE.match(cleaned):
            return True, ""
        return False, f"Invalid phone number: {value}"

    @classmethod
    def _validate_credit_card(cls, value: str) -> Tuple[bool, str]:
        cleaned = re.sub(r"[\s\-]", "", value)
        if cleaned.isdigit() and len(cleaned) in (13, 14, 15, 16):
            return True, ""
        return False, f"Invalid credit card number"


# ---------------------------------------------------------------------------
# Core validators
# ---------------------------------------------------------------------------

class BaseValidator:
    """Base class for all field validators."""

    def __init__(self, name: str = "base") -> None:
        self.name = name
        self._enabled = True

    def validate(self, value: Any, path: str = "") -> ValidationResult:
        raise NotImplementedError

    def enable(self) -> None:
        self._enabled = True

    def disable(self) -> None:
        self._enabled = False

    @property
    def enabled(self) -> bool:
        return self._enabled


class TypeValidator(BaseValidator):
    """Validates the type of a value."""

    TYPE_MAP: Dict[str, Tuple[Type, ...]] = {
        "string": (str,),
        "str": (str,),
        "integer": (int,),
        "int": (int,),
        "number": (int, float),
        "float": (float,),
        "boolean": (bool,),
        "bool": (bool,),
        "array": (list,),
        "list": (list,),
        "object": (dict,),
        "dict": (dict,),
        "null": (type(None),),
    }

    def __init__(self, expected_type: str, nullable: bool = False) -> None:
        super().__init__(name=f"type_{expected_type}")
        self.expected_type = expected_type
        self.nullable = nullable

    def validate(self, value: Any, path: str = "") -> ValidationResult:
        result = ValidationResult()
        if value is None and self.nullable:
            return result

        type_tuple = self.TYPE_MAP.get(self.expected_type)
        if type_tuple is None:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.SCHEMA_ERROR,
                path=path,
                message=f"Unknown type: {self.expected_type}",
            ))
            return result

        if not isinstance(value, type_tuple):
            result.add_error(ValidationError(
                error_type=ValidationErrorType.TYPE_MISMATCH,
                path=path,
                message=f"Expected {self.expected_type}, got {type(value).__name__}",
                expected=self.expected_type,
                actual=type(value).__name__,
            ))
        return result


class RangeValidator(BaseValidator):
    """Validates numeric range constraints."""

    def __init__(
        self,
        minimum: Optional[float] = None,
        maximum: Optional[float] = None,
        exclusive_min: Optional[float] = None,
        exclusive_max: Optional[float] = None,
    ) -> None:
        super().__init__(name="range")
        self.minimum = minimum
        self.maximum = maximum
        self.exclusive_min = exclusive_min
        self.exclusive_max = exclusive_max

    def validate(self, value: Any, path: str = "") -> ValidationResult:
        result = ValidationResult()
        if not isinstance(value, (int, float)):
            return result

        if self.minimum is not None and value < self.minimum:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.VALUE_OUT_OF_RANGE,
                path=path,
                message=f"Value {value} is less than minimum {self.minimum}",
                expected=f">= {self.minimum}",
                actual=value,
            ))
        if self.maximum is not None and value > self.maximum:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.VALUE_OUT_OF_RANGE,
                path=path,
                message=f"Value {value} is greater than maximum {self.maximum}",
                expected=f"<= {self.maximum}",
                actual=value,
            ))
        if self.exclusive_min is not None and value <= self.exclusive_min:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.VALUE_OUT_OF_RANGE,
                path=path,
                message=f"Value {value} must be greater than {self.exclusive_min}",
                expected=f"> {self.exclusive_min}",
                actual=value,
            ))
        if self.exclusive_max is not None and value >= self.exclusive_max:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.VALUE_OUT_OF_RANGE,
                path=path,
                message=f"Value {value} must be less than {self.exclusive_max}",
                expected=f"< {self.exclusive_max}",
                actual=value,
            ))
        return result


class LengthValidator(BaseValidator):
    """Validates length constraints on strings, lists, and dicts."""

    def __init__(
        self,
        min_length: Optional[int] = None,
        max_length: Optional[int] = None,
    ) -> None:
        super().__init__(name="length")
        self.min_length = min_length
        self.max_length = max_length

    def validate(self, value: Any, path: str = "") -> ValidationResult:
        result = ValidationResult()
        if not isinstance(value, (str, list, dict, tuple)):
            return result

        length = len(value)
        if self.min_length is not None and length < self.min_length:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.LENGTH_VIOLATION,
                path=path,
                message=f"Length {length} is less than minimum {self.min_length}",
                expected=f">= {self.min_length}",
                actual=length,
            ))
        if self.max_length is not None and length > self.max_length:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.LENGTH_VIOLATION,
                path=path,
                message=f"Length {length} exceeds maximum {self.max_length}",
                expected=f"<= {self.max_length}",
                actual=length,
            ))
        return result


class PatternValidator(BaseValidator):
    """Validates a value against a regex pattern."""

    def __init__(self, pattern: str, negate: bool = False) -> None:
        super().__init__(name="pattern")
        self.pattern = re.compile(pattern)
        self.pattern_str = pattern
        self.negate = negate

    def validate(self, value: Any, path: str = "") -> ValidationResult:
        result = ValidationResult()
        text = str(value)
        matched = bool(self.pattern.search(text))
        if self.negate:
            matched = not matched
        if not matched:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.PATTERN_MISMATCH,
                path=path,
                message=f"Value does not match pattern '{self.pattern_str}'",
                expected=self.pattern_str,
                actual=text,
            ))
        return result


class EnumValidator(BaseValidator):
    """Validates that a value is one of a set of allowed values."""

    def __init__(self, allowed: List[Any], case_sensitive: bool = True) -> None:
        super().__init__(name="enum")
        self.allowed = allowed
        self.case_sensitive = case_sensitive

    def validate(self, value: Any, path: str = "") -> ValidationResult:
        result = ValidationResult()
        check_value = value
        check_allowed = self.allowed
        if not self.case_sensitive and isinstance(value, str):
            check_value = value.lower()
            check_allowed = [a.lower() if isinstance(a, str) else a for a in self.allowed]
        if check_value not in check_allowed:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.ENUM_VIOLATION,
                path=path,
                message=f"Value '{value}' not in allowed values",
                expected=self.allowed,
                actual=value,
            ))
        return result


class FormatValidator(BaseValidator):
    """Validates format using built-in format patterns."""

    def __init__(self, format_name: str) -> None:
        super().__init__(name=f"format_{format_name}")
        self.format_name = format_name

    def validate(self, value: Any, path: str = "") -> ValidationResult:
        result = ValidationResult()
        valid, msg = FormatValidators.validate(self.format_name, value)
        if not valid:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.FORMAT_INVALID,
                path=path,
                message=msg,
                expected=self.format_name,
                actual=str(value),
            ))
        return result


class CustomValidator(BaseValidator):
    """Validates using a user-supplied callable."""

    def __init__(
        self,
        name: str,
        check_fn: Callable[[Any], Tuple[bool, str]],
    ) -> None:
        super().__init__(name=name)
        self._check_fn = check_fn

    def validate(self, value: Any, path: str = "") -> ValidationResult:
        result = ValidationResult()
        try:
            passed, msg = self._check_fn(value)
            if not passed:
                result.add_error(ValidationError(
                    error_type=ValidationErrorType.CUSTOM_FAILED,
                    path=path,
                    message=msg or f"Custom validation '{self.name}' failed",
                ))
        except Exception as exc:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.CUSTOM_FAILED,
                path=path,
                message=f"Custom validator '{self.name}' raised {type(exc).__name__}: {exc}",
            ))
        return result


# ---------------------------------------------------------------------------
# Composite field validation
# ---------------------------------------------------------------------------

@dataclass
class FieldValidationRule:
    """Combines multiple validators for a single field."""
    field_name: str
    validators: List[BaseValidator] = field(default_factory=list)
    nullable: bool = False
    sanitize_fn: Optional[Callable[[Any], Any]] = None

    def validate(self, value: Any, path: str = "") -> ValidationResult:
        result = ValidationResult()
        if value is None and self.nullable:
            return result
        if value is None and not self.nullable:
            result.add_error(ValidationError(
                error_type=ValidationErrorType.REQUIRED_MISSING,
                path=path or self.field_name,
                message=f"Field '{self.field_name}' is required but got null",
            ))
            return result

        for validator in self.validators:
            if validator.enabled:
                vr = validator.validate(value, path=path or self.field_name)
                result.merge(vr)
        return result


# ---------------------------------------------------------------------------
# Input / Output validators
# ---------------------------------------------------------------------------

class InputValidator:
    """Validates input data against registered field schemas."""

    def __init__(self, strict: bool = False) -> None:
        self._strict = strict
        self._schemas: Dict[str, SchemaDefinition] = {}
        self._field_rules: Dict[str, List[FieldValidationRule]] = defaultdict(list)
        self._global_schemas: List[SchemaDefinition] = []
        self._total_validations = 0
        self._total_errors = 0
        logger.info("InputValidator initialized (strict=%s)", strict)

    def add_schema(self, name: str, schema: Union[SchemaDefinition, Dict[str, Any]]) -> None:
        if isinstance(schema, dict):
            schema_def = self._dict_to_schema(name, schema)
        else:
            schema_def = schema
        self._schemas[name] = schema_def
        logger.debug("Added schema '%s' with %d fields", name, len(schema_def.fields))

    def add_global_schema(self, schema: SchemaDefinition) -> None:
        self._global_schemas.append(schema)

    def add_field_rule(self, rule: FieldValidationRule) -> None:
        self._field_rules[rule.field_name].append(rule)

    def add_field_rules(self, rules: List[FieldValidationRule]) -> None:
        for rule in rules:
            self.add_field_rule(rule)

    def remove_schema(self, name: str) -> bool:
        return self._schemas.pop(name, None) is not None

    def get_schema(self, name: str) -> Optional[SchemaDefinition]:
        return self._schemas.get(name)

    def validate(
        self,
        data: Dict[str, Any],
        schema_name: Optional[str] = None,
        extra_context: Optional[Dict[str, Any]] = None,
    ) -> ValidationResult:
        """Validate input data against a named schema or field rules."""
        start = time.monotonic()
        result = ValidationResult(sanitized_data=copy.deepcopy(data))

        # Apply global schemas
        for schema in self._global_schemas:
            sr = self._validate_dict_with_schema(data, schema)
            result.merge(sr)

        # Apply named schema
        if schema_name and schema_name in self._schemas:
            schema = self._schemas[schema_name]
            sr = self._validate_dict_with_schema(data, schema)
            result.merge(sr)

        # Apply field rules
        for field_name, rules in self._field_rules.items():
            value = data.get(field_name)
            for rule in rules:
                fr = rule.validate(value, path=field_name)
                result.merge(fr)
                if rule.sanitize_fn and value is not None:
                    try:
                        result.sanitized_data[field_name] = rule.sanitize_fn(value)
                    except Exception:
                        pass

        result.duration_ms = (time.monotonic() - start) * 1000
        self._total_validations += 1
        if not result.valid:
            self._total_errors += 1

        return result

    def validate_async(self, data: Dict[str, Any], schema_name: Optional[str] = None) -> asyncio.coroutine:
        loop = asyncio.get_event_loop()
        return loop.run_in_executor(None, lambda: self.validate(data, schema_name))

    def _validate_dict_with_schema(
        self,
        data: Dict[str, Any],
        schema: SchemaDefinition,
    ) -> ValidationResult:
        result = ValidationResult()

        for field_name, field_schema in schema.fields.items():
            value = data.get(field_name)

            # Required check
            if field_schema.required and field_name not in data:
                result.add_error(ValidationError(
                    error_type=ValidationErrorType.REQUIRED_MISSING,
                    path=field_name,
                    message=f"Required field '{field_name}' is missing",
                ))
                continue

            if value is None:
                if not field_schema.nullable:
                    result.add_error(ValidationError(
                        error_type=ValidationErrorType.REQUIRED_MISSING,
                        path=field_name,
                        message=f"Field '{field_name}' is null but not nullable",
                    ))
                continue

            # Type check
            if field_schema.type:
                tv = TypeValidator(field_schema.type, field_schema.nullable)
                tr = tv.validate(value, path=field_name)
                result.merge(tr)
                if not tr.valid:
                    continue

            # Range check
            if field_schema.type in ("int", "integer", "float", "number"):
                rv = RangeValidator(
                    minimum=field_schema.minimum,
                    maximum=field_schema.maximum,
                    exclusive_min=field_schema.exclusive_minimum,
                    exclusive_max=field_schema.exclusive_maximum,
                )
                result.merge(rv.validate(value, path=field_name))

            # Length check
            if field_schema.min_length is not None or field_schema.max_length is not None:
                lv = LengthValidator(field_schema.min_length, field_schema.max_length)
                result.merge(lv.validate(value, path=field_name))

            # Pattern check
            if field_schema.pattern:
                pv = PatternValidator(field_schema.pattern)
                result.merge(pv.validate(value, path=field_name))

            # Enum check
            if field_schema.enum:
                ev = EnumValidator(field_schema.enum)
                result.merge(ev.validate(value, path=field_name))

            # Format check
            if field_schema.format:
                fv = FormatValidator(field_schema.format)
                result.merge(fv.validate(value, path=field_name))

            # Custom validator
            if field_schema.custom_validator:
                cv = CustomValidator(f"custom_{field_name}", field_schema.custom_validator)
                result.merge(cv.validate(value, path=field_name))

        # Check for extra fields if additional_properties is False
        if not schema.additional_properties:
            known = set(schema.fields.keys())
            for key in data:
                if key not in known:
                    result.add_error(ValidationError(
                        error_type=ValidationErrorType.SCHEMA_ERROR,
                        path=key,
                        message=f"Unexpected field '{key}'",
                        severity=Severity.WARNING,
                    ))

        return result

    def _dict_to_schema(self, name: str, data: Dict[str, Any]) -> SchemaDefinition:
        """Convert a JSON Schema-like dict to a SchemaDefinition."""
        schema = SchemaDefinition(
            name=name,
            additional_properties=data.get("additionalProperties", True),
            description=data.get("description", ""),
        )
        properties = data.get("properties", {})
        required_fields = set(data.get("required", []))

        for field_name, field_def in properties.items():
            if isinstance(field_def, dict):
                fs = FieldSchema(
                    name=field_name,
                    type=field_def.get("type"),
                    required=field_name in required_fields,
                    nullable=field_def.get("nullable", False),
                    minimum=field_def.get("minimum"),
                    maximum=field_def.get("maximum"),
                    exclusive_minimum=field_def.get("exclusiveMinimum"),
                    exclusive_maximum=field_def.get("exclusiveMaximum"),
                    min_length=field_def.get("minLength"),
                    max_length=field_def.get("maxLength"),
                    pattern=field_def.get("pattern"),
                    enum=field_def.get("enum"),
                    format=field_def.get("format"),
                    description=field_def.get("description", ""),
                )
                schema.add_field(fs)
        return schema

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_validations": self._total_validations,
            "total_errors": self._total_errors,
            "schemas": len(self._schemas),
            "field_rules": sum(len(v) for v in self._field_rules.values()),
        }


class OutputValidator:
    """Validates output data produced by agents."""

    def __init__(self, strict: bool = False) -> None:
        self._strict = strict
        self._schemas: Dict[str, SchemaDefinition] = {}
        self._output_rules: List[Callable[[Dict[str, Any]], ValidationResult]] = []
        self._total_validations = 0
        self._total_errors = 0
        logger.info("OutputValidator initialized (strict=%s)", strict)

    def add_schema(self, name: str, schema: Union[SchemaDefinition, Dict[str, Any]]) -> None:
        if isinstance(schema, dict):
            schema_def = self._dict_to_schema(name, schema)
        else:
            schema_def = schema
        self._schemas[name] = schema_def

    def add_rule(self, rule_fn: Callable[[Dict[str, Any]], ValidationResult]) -> None:
        self._output_rules.append(rule_fn)

    def validate(
        self,
        data: Dict[str, Any],
        schema_name: Optional[str] = None,
    ) -> ValidationResult:
        start = time.monotonic()
        result = ValidationResult(sanitized_data=copy.deepcopy(data))

        if schema_name and schema_name in self._schemas:
            schema = self._schemas[schema_name]
            input_val = InputValidator(strict=self._strict)
            sr = input_val._validate_dict_with_schema(data, schema)
            result.merge(sr)

        for rule_fn in self._output_rules:
            try:
                rr = rule_fn(data)
                result.merge(rr)
            except Exception as exc:
                result.add_error(ValidationError(
                    error_type=ValidationErrorType.CUSTOM_FAILED,
                    path="<output_rule>",
                    message=f"Output rule raised {type(exc).__name__}: {exc}",
                ))

        result.duration_ms = (time.monotonic() - start) * 1000
        self._total_validations += 1
        if not result.valid:
            self._total_errors += 1

        return result

    def validate_async(self, data: Dict[str, Any], schema_name: Optional[str] = None) -> asyncio.coroutine:
        loop = asyncio.get_event_loop()
        return loop.run_in_executor(None, lambda: self.validate(data, schema_name))

    def _dict_to_schema(self, name: str, data: Dict[str, Any]) -> SchemaDefinition:
        input_val = InputValidator()
        return input_val._dict_to_schema(name, data)

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_validations": self._total_validations,
            "total_errors": self._total_errors,
            "schemas": len(self._schemas),
            "rules": len(self._output_rules),
        }


# ---------------------------------------------------------------------------
# Convenience builders
# ---------------------------------------------------------------------------

def string_field(
    name: str,
    required: bool = True,
    min_length: Optional[int] = None,
    max_length: Optional[int] = None,
    pattern: Optional[str] = None,
    format: Optional[str] = None,
    nullable: bool = False,
) -> FieldSchema:
    return FieldSchema(
        name=name, type="string", required=required,
        min_length=min_length, max_length=max_length,
        pattern=pattern, format=format, nullable=nullable,
    )


def integer_field(
    name: str,
    required: bool = True,
    minimum: Optional[int] = None,
    maximum: Optional[int] = None,
) -> FieldSchema:
    return FieldSchema(
        name=name, type="integer", required=required,
        minimum=minimum, maximum=maximum,
    )


def number_field(
    name: str,
    required: bool = True,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
) -> FieldSchema:
    return FieldSchema(
        name=name, type="number", required=required,
        minimum=minimum, maximum=maximum,
    )


def boolean_field(name: str, required: bool = True) -> FieldSchema:
    return FieldSchema(name=name, type="boolean", required=required)


def array_field(
    name: str,
    required: bool = True,
    min_length: Optional[int] = None,
    max_length: Optional[int] = None,
) -> FieldSchema:
    return FieldSchema(
        name=name, type="array", required=required,
        min_length=min_length, max_length=max_length,
    )


def enum_field(
    name: str,
    allowed: List[Any],
    required: bool = True,
) -> FieldSchema:
    return FieldSchema(name=name, required=required, enum=allowed)


def email_field(name: str = "email", required: bool = True) -> FieldSchema:
    return FieldSchema(name=name, type="string", format="email", required=required)


def url_field(name: str = "url", required: bool = True) -> FieldSchema:
    return FieldSchema(name=name, type="string", format="url", required=required)
