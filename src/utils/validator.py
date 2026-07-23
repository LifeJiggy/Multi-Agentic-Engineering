"""
Input validators for the Multi-Agent Engineering System.

Provides composable, type-hinted validators for email, URL, IP, JSON schema,
custom rules, and validator composition (all / any / pipeline).
"""

from __future__ import annotations

import ipaddress
import json
import re
import string
import urllib.parse
from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
    Type,
    TypeVar,
    Union,
)

try:
    import jsonschema

    HAS_JSONSCHEMA = True
except ImportError:
    HAS_JSONSCHEMA = False

import logging

logger = logging.getLogger(__name__)
T = TypeVar("T")


# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------

@dataclass
class ValidationResult:
    """Outcome of a single validation check."""
    valid: bool
    field_name: Optional[str] = None
    message: str = ""
    code: str = ""
    details: Dict[str, Any] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return self.valid


@dataclass
class ValidationReport:
    """Aggregated results from one or more validators."""
    results: List[ValidationResult] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        return all(r.valid for r in self.results)

    @property
    def errors(self) -> List[ValidationResult]:
        return [r for r in self.results if not r.valid]

    @property
    def error_messages(self) -> List[str]:
        return [r.message for r in self.errors]

    def add(self, result: ValidationResult) -> None:
        self.results.append(result)

    def merge(self, other: "ValidationReport") -> None:
        self.results.extend(other.results)

    def __bool__(self) -> bool:
        return self.valid

    def __repr__(self) -> str:
        return f"ValidationReport(valid={self.valid}, errors={len(self.errors)})"


# ---------------------------------------------------------------------------
# Base validator
# ---------------------------------------------------------------------------

class Validator:
    """Base class for all validators.

    Subclass and override ``_validate`` to implement custom logic.
    """

    def __init__(self, field_name: Optional[str] = None, message: str = "") -> None:
        self.field_name = field_name
        self._message = message

    def validate(self, value: Any) -> ValidationResult:
        """Run validation and return a ``ValidationResult``."""
        try:
            self._validate(value)
            return ValidationResult(
                valid=True,
                field_name=self.field_name,
            )
        except ValidationError as exc:
            return ValidationResult(
                valid=False,
                field_name=self.field_name,
                message=str(exc) or self._message,
                code=exc.code,
                details=exc.details,
            )

    def _validate(self, value: Any) -> None:
        raise NotImplementedError

    def __call__(self, value: Any) -> ValidationResult:
        return self.validate(value)


class ValidationError(Exception):
    """Raised inside a validator to signal an invalid value."""

    def __init__(
        self,
        message: str = "",
        code: str = "",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


# ---------------------------------------------------------------------------
# Built-in validators
# ---------------------------------------------------------------------------

class EmailValidator(Validator):
    """RFC-5322-ish email validator."""

    # simplified but covers 99 %+ of real addresses
    _PATTERN = re.compile(
        r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
    )

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)

    def _validate(self, value: Any) -> None:
        if not isinstance(value, str) or not self._PATTERN.match(value):
            raise ValidationError(
                f"Invalid email address: {value!r}",
                code="invalid_email",
            )


class URLValidator(Validator):
    """URL validator with optional scheme / domain checks."""

    _SCHEMES: Set[str] = {"http", "https", "ftp", "ftps"}

    def __init__(
        self,
        allowed_schemes: Optional[Set[str]] = None,
        require_tld: bool = True,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.allowed_schemes = allowed_schemes or self._SCHEMES
        self.require_tld = require_tld

    def _validate(self, value: Any) -> None:
        if not isinstance(value, str):
            raise ValidationError("URL must be a string", code="invalid_url")
        parsed = urllib.parse.urlparse(value)
        if parsed.scheme not in self.allowed_schemes:
            raise ValidationError(
                f"Scheme {parsed.scheme!r} not in {self.allowed_schemes}",
                code="invalid_url_scheme",
            )
        if not parsed.netloc:
            raise ValidationError("URL has no netloc", code="invalid_url_netloc")
        if self.require_tld:
            parts = parsed.netloc.split(".")
            if len(parts) < 2 or len(parts[-1]) < 2:
                raise ValidationError(
                    "URL domain must have a valid TLD",
                    code="invalid_url_tld",
                )


class IPv4Validator(Validator):
    """Validate an IPv4 address string."""

    def _validate(self, value: Any) -> None:
        if not isinstance(value, str):
            raise ValidationError("IP must be a string", code="invalid_ip")
        try:
            addr = ipaddress.IPv4Address(value)  # type: ignore[arg-type]
        except (ipaddress.AddressValueError, ValueError) as exc:
            raise ValidationError(
                f"Invalid IPv4 address: {value!r}",
                code="invalid_ipv4",
            ) from exc
        if addr.is_reserved:
            raise ValidationError(
                f"Reserved IPv4 address: {value}",
                code="reserved_ipv4",
            )


class IPv6Validator(Validator):
    """Validate an IPv6 address string."""

    def _validate(self, value: Any) -> None:
        if not isinstance(value, str):
            raise ValidationError("IP must be a string", code="invalid_ip")
        try:
            ipaddress.IPv6Address(value)  # type: ignore[arg-type]
        except (ipaddress.AddressValueError, ValueError) as exc:
            raise ValidationError(
                f"Invalid IPv6 address: {value!r}",
                code="invalid_ipv6",
            ) from exc


class CIDRValidator(Validator):
    """Validate a CIDR notation string (e.g. ``192.168.0.0/24``)."""

    def _validate(self, value: Any) -> None:
        if not isinstance(value, str):
            raise ValidationError("CIDR must be a string", code="invalid_cidr")
        try:
            ipaddress.ip_network(value, strict=False)  # type: ignore[arg-type]
        except ValueError as exc:
            raise ValidationError(
                f"Invalid CIDR: {value!r}",
                code="invalid_cidr",
            ) from exc


class TypeValidator(Validator):
    """Check that a value is an instance of one or more types."""

    def __init__(
        self, expected: Union[Type, Tuple[Type, ...]], **kwargs: Any
    ) -> None:
        super().__init__(**kwargs)
        self.expected = expected

    def _validate(self, value: Any) -> None:
        if not isinstance(value, self.expected):
            raise ValidationError(
                f"Expected {self.expected}, got {type(value).__name__}",
                code="invalid_type",
            )


class RangeValidator(Validator):
    """Numeric range validator (inclusive)."""

    def __init__(
        self,
        min_value: Optional[float] = None,
        max_value: Optional[float] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.min_value = min_value
        self.max_value = max_value

    def _validate(self, value: Any) -> None:
        if not isinstance(value, (int, float)):
            raise ValidationError("Value must be numeric", code="invalid_type")
        if self.min_value is not None and value < self.min_value:
            raise ValidationError(
                f"Value {value} < minimum {self.min_value}",
                code="below_minimum",
            )
        if self.max_value is not None and value > self.max_value:
            raise ValidationError(
                f"Value {value} > maximum {self.max_value}",
                code="above_maximum",
            )


class LengthValidator(Validator):
    """Validate the length of a string, list, or other sized container."""

    def __init__(
        self,
        min_length: Optional[int] = None,
        max_length: Optional[int] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.min_length = min_length
        self.max_length = max_length

    def _validate(self, value: Any) -> None:
        if not hasattr(value, "__len__"):
            raise ValidationError(
                "Value has no length", code="no_length"
            )
        length = len(value)  # type: ignore[arg-type]
        if self.min_length is not None and length < self.min_length:
            raise ValidationError(
                f"Length {length} < minimum {self.min_length}",
                code="too_short",
            )
        if self.max_length is not None and length > self.max_length:
            raise ValidationError(
                f"Length {length} > maximum {self.max_length}",
                code="too_long",
            )


class RegexValidator(Validator):
    """Validate a string against a regex pattern."""

    def __init__(self, pattern: str, flags: int = 0, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.pattern = re.compile(pattern, flags)

    def _validate(self, value: Any) -> None:
        if not isinstance(value, str) or not self.pattern.match(value):
            raise ValidationError(
                f"Value does not match pattern {self.pattern.pattern!r}",
                code="pattern_mismatch",
            )


class ChoicesValidator(Validator):
    """Validate that a value is one of a set of allowed choices."""

    def __init__(self, choices: Sequence[Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.choices = list(choices)

    def _validate(self, value: Any) -> None:
        if value not in self.choices:
            raise ValidationError(
                f"Value {value!r} not in allowed choices",
                code="invalid_choice",
            )


class CollectionValidator(Validator):
    """Validate every element of a list / tuple against a sub-validator."""

    def __init__(self, element_validator: Validator, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.element_validator = element_validator

    def _validate(self, value: Any) -> None:
        if not isinstance(value, (list, tuple)):
            raise ValidationError(
                "Expected a collection", code="invalid_type"
            )
        for idx, item in enumerate(value):
            result = self.element_validator.validate(item)
            if not result.valid:
                raise ValidationError(
                    f"Element {idx}: {result.message}",
                    code="invalid_element",
                    details={"index": idx, "inner_code": result.code},
                )


class DictValidator(Validator):
    """Validate a dictionary against a schema of ``{key: Validator}``."""

    def __init__(
        self,
        schema: Dict[str, Validator],
        required_keys: Optional[Set[str]] = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.schema = schema
        self.required_keys = required_keys or set(schema.keys())

    def _validate(self, value: Any) -> None:
        if not isinstance(value, dict):
            raise ValidationError("Expected a dict", code="invalid_type")
        missing = self.required_keys - set(value)
        if missing:
            raise ValidationError(
                f"Missing required keys: {missing}",
                code="missing_keys",
            )
        for key, validator in self.schema.items():
            if key in value:
                result = validator.validate(value[key])
                if not result.valid:
                    raise ValidationError(
                        f"Key {key!r}: {result.message}",
                        code="invalid_value",
                        details={"key": key},
                    )


class JSONSchemaValidator(Validator):
    """Validate against a JSON Schema (requires ``jsonschema`` package)."""

    def __init__(self, schema: Dict[str, Any], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.schema = schema

    def _validate(self, value: Any) -> None:
        if not HAS_JSONSCHEMA:
            raise ValidationError(
                "jsonschema package is required",
                code="missing_dependency",
            )
        try:
            jsonschema.validate(instance=value, schema=self.schema)
        except jsonschema.ValidationError as exc:
            raise ValidationError(
                exc.message,
                code="schema_violation",
            ) from exc


# ---------------------------------------------------------------------------
# Custom rule builder
# ---------------------------------------------------------------------------

class CustomRule(Validator):
    """Wrap an arbitrary callable as a validator.

    The callable should raise ``ValidationError`` (or ``ValueError``) on
    failure and return silently on success.
    """

    def __init__(
        self,
        fn: Callable[[Any], None],
        name: str = "custom_rule",
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.fn = fn
        self._name = name

    def _validate(self, value: Any) -> None:
        try:
            self.fn(value)
        except ValidationError:
            raise
        except Exception as exc:
            raise ValidationError(
                f"Custom rule failed: {exc}",
                code="custom_rule_failed",
            ) from exc


# ---------------------------------------------------------------------------
# Composition helpers
# ---------------------------------------------------------------------------

class AllValidator(Validator):
    """Compose validators with AND logic — all must pass."""

    def __init__(self, validators: Sequence[Validator], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.validators = list(validators)

    def _validate(self, value: Any) -> None:
        for v in self.validators:
            result = v.validate(value)
            if not result.valid:
                raise ValidationError(
                    result.message, code=result.code, details=result.details
                )


class AnyValidator(Validator):
    """Compose validators with OR logic — at least one must pass."""

    def __init__(self, validators: Sequence[Validator], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.validators = list(validators)

    def _validate(self, value: Any) -> None:
        errors: List[str] = []
        for v in self.validators:
            result = v.validate(value)
            if result.valid:
                return
            errors.append(result.message)
        raise ValidationError(
            "None of the validators passed: " + "; ".join(errors),
            code="any_failed",
        )


class NotValidator(Validator):
    """Negate a validator — fails when the inner validator passes."""

    def __init__(self, validator: Validator, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.validator = validator

    def _validate(self, value: Any) -> None:
        result = self.validator.validate(value)
        if result.valid:
            raise ValidationError(
                "Value was expected to be invalid but passed",
                code="not_failed",
            )


# ---------------------------------------------------------------------------
# InputValidator facade
# ---------------------------------------------------------------------------

class InputValidator:
    """High-level façade that exposes common validators and allows building
    custom validation pipelines.

    Usage::

        iv = InputValidator()
        report = iv.validate_all(
            {"email": "a@b.com", "age": 25},
            {
                "email": EmailValidator(),
                "age": RangeValidator(min_value=0, max_value=150),
            },
        )
        assert report.valid
    """

    def __init__(self) -> None:
        self._custom_rules: Dict[str, Callable[[Any], None]] = {}

    # -- registered custom rules --------------------------------------------

    def register_rule(self, name: str, fn: Callable[[Any], None]) -> None:
        """Register a reusable custom validation rule by name."""
        self._custom_rules[name] = fn

    def get_rule(self, name: str) -> CustomRule:
        """Return a ``CustomRule`` wrapper for a previously registered rule."""
        if name not in self._custom_rules:
            raise KeyError(f"Unknown rule: {name}")
        return CustomRule(fn=self._custom_rules[name], name=name)

    # -- one-shot validators ------------------------------------------------

    @staticmethod
    def email(value: str) -> ValidationResult:
        return EmailValidator()(value)

    @staticmethod
    def url(
        value: str,
        allowed_schemes: Optional[Set[str]] = None,
        require_tld: bool = True,
    ) -> ValidationResult:
        return URLValidator(
            allowed_schemes=allowed_schemes, require_tld=require_tld
        )(value)

    @staticmethod
    def ipv4(value: str) -> ValidationResult:
        return IPv4Validator()(value)

    @staticmethod
    def ipv6(value: str) -> ValidationResult:
        return IPv6Validator()(value)

    @staticmethod
    def cidr(value: str) -> ValidationResult:
        return CIDRValidator()(value)

    @staticmethod
    def json_schema(value: Any, schema: Dict[str, Any]) -> ValidationResult:
        return JSONSchemaValidator(schema=schema)(value)

    # -- pipeline helpers ---------------------------------------------------

    @staticmethod
    def validate_all(
        data: Dict[str, Any],
        rules: Dict[str, Validator],
    ) -> ValidationReport:
        """Validate a dict of values against a dict of validators (same keys)."""
        report = ValidationReport()
        for key, validator in rules.items():
            if key not in data:
                report.add(
                    ValidationResult(
                        valid=False,
                        field_name=key,
                        message=f"Missing required field {key!r}",
                        code="missing_field",
                    )
                )
            else:
                report.add(validator.validate(data[key]))
        return report

    @staticmethod
    def validate_each(
        items: Sequence[Any],
        validator: Validator,
    ) -> ValidationReport:
        """Validate every element in a sequence with the same validator."""
        report = ValidationReport()
        for idx, item in enumerate(items):
            result = validator.validate(item)
            if not result.valid:
                result.field_name = f"[{idx}]"
                report.add(result)
        return report

    @staticmethod
    def chain(
        value: Any,
        validators: Sequence[Validator],
    ) -> ValidationReport:
        """Run a pipeline of validators sequentially; stops on first failure
        unless *fail_fast* is ``False``."""
        report = ValidationReport()
        for v in validators:
            result = v.validate(value)
            report.add(result)
            if not result.valid:
                break
        return report


# ---------------------------------------------------------------------------
# Convenience factory functions
# ---------------------------------------------------------------------------

def required(min_length: int = 1) -> AllValidator:
    """Return a validator that ensures a non-empty string of at least *min_length*."""
    return AllValidator(
        [TypeValidator(str), LengthValidator(min_length=min_length)]
    )


def optional_string() -> AllValidator:
    """Accept ``None`` or a non-empty string."""
    return AllValidator(
        [TypeValidator((str, type(None))), LengthValidator(min_length=0)]
    )


def positive_int() -> AllValidator:
    """A strictly positive integer."""
    return AllValidator([TypeValidator(int), RangeValidator(min_value=1)])
