"""
Format conversion and rendering utilities for the Multi-Agent Engineering
System.

Provides bidirectional conversion between JSON, YAML, TOML, and CSV;
template rendering with custom filters; number formatting with SI prefixes;
and date/time formatting helpers.
"""

from __future__ import annotations

import csv
import datetime
import io
import json
import logging
import math
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Union

logger = logging.getLogger(__name__)

# Optional imports with fallbacks
try:
    import yaml

    HAS_YAML = True
except ImportError:
    HAS_YAML = False

try:
    import tomllib  # Python 3.11+
except ImportError:
    try:
        import tomli as tomllib  # type: ignore[no-redef]

        HAS_TOML = True
    except ImportError:
        HAS_TOML = False
        tomllib = None  # type: ignore[assignment]

try:
    import tomli_w  # type: ignore[import-untyped]

    HAS_TOML_W = True
except ImportError:
    HAS_TOML_W = False


# ---------------------------------------------------------------------------
# FormatConverter
# ---------------------------------------------------------------------------

class FormatConverter:
    """Bidirectional conversion between common data formats.

    All methods are static.  Returns strings for serialization or
    Python dicts/lists for deserialization.
    """

    # -- JSON <-> YAML ------------------------------------------------------

    @staticmethod
    def json_to_yaml(text: str, indent: int = 2) -> str:
        """Convert a JSON string to YAML.

        Raises ``ImportError`` if ``pyyaml`` is not installed.
        """
        if not HAS_YAML:
            raise ImportError(
                "pyyaml is required for YAML conversion. "
                "Install with: pip install pyyaml"
            )
        data = json.loads(text)
        return yaml.dump(data, default_flow_style=False, indent=indent, allow_unicode=True)

    @staticmethod
    def yaml_to_json(text: str, indent: int = 2) -> str:
        """Convert a YAML string to JSON."""
        if not HAS_YAML:
            raise ImportError("pyyaml is required for YAML conversion.")
        data = yaml.safe_load(text)
        return json.dumps(data, indent=indent, ensure_ascii=False, default=str)

    @staticmethod
    def dict_to_yaml(data: dict, indent: int = 2) -> str:
        """Convert a Python dict to YAML string."""
        if not HAS_YAML:
            raise ImportError("pyyaml is required for YAML conversion.")
        return yaml.dump(data, default_flow_style=False, indent=indent, allow_unicode=True)

    @staticmethod
    def yaml_to_dict(text: str) -> dict:
        """Parse YAML string to Python dict."""
        if not HAS_YAML:
            raise ImportError("pyyaml is required for YAML conversion.")
        return yaml.safe_load(text) or {}

    # -- JSON <-> TOML ------------------------------------------------------

    @staticmethod
    def json_to_toml(data: dict, indent: int = 4) -> str:
        """Convert a Python dict to TOML string."""
        if HAS_TOML_W:
            return tomli_w.dumps(data)
        return FormatConverter._manual_toml_dump(data, indent=indent)

    @staticmethod
    def toml_to_json(text: str, indent: int = 2) -> str:
        """Convert a TOML string to JSON."""
        data = FormatConverter.toml_to_dict(text)
        return json.dumps(data, indent=indent, ensure_ascii=False, default=str)

    @staticmethod
    def toml_to_dict(text: str) -> dict:
        """Parse TOML string to Python dict."""
        if not HAS_TOML or tomllib is None:
            raise ImportError(
                "tomllib (Python 3.11+) or tomli is required for TOML parsing."
            )
        return tomllib.loads(text)

    @staticmethod
    def _manual_toml_dump(data: dict, indent: int = 4, _prefix: str = "") -> str:
        """Minimal TOML writer for simple dicts (no arrays of tables)."""
        lines: List[str] = []
        simple: Dict[str, Any] = {}
        nested: Dict[str, dict] = {}

        for key, value in data.items():
            if isinstance(value, dict):
                nested[key] = value
            else:
                simple[key] = value

        for key, value in simple.items():
            lines.append(f"{key} = {FormatConverter._toml_value(value)}")

        for key, section in nested.items():
            full_key = f"{_prefix}.{key}" if _prefix else key
            lines.append(f"\n[{full_key}]")
            lines.append(FormatConverter._manual_toml_dump(section, indent, full_key))

        return "\n".join(lines)

    @staticmethod
    def _toml_value(value: Any) -> str:
        if isinstance(value, str):
            return f'"{value}"'
        if isinstance(value, bool):
            return "true" if value else "false"
        if isinstance(value, (int, float)):
            return str(value)
        if isinstance(value, list):
            inner = ", ".join(FormatConverter._toml_value(v) for v in value)
            return f"[{inner}]"
        return f'"{value}"'

    # -- CSV ----------------------------------------------------------------

    @staticmethod
    def csv_to_dicts(
        text: str,
        delimiter: str = ",",
        quotechar: str = '"',
    ) -> List[dict]:
        """Parse CSV text into a list of dicts (header row as keys)."""
        reader = csv.DictReader(
            io.StringIO(text),
            delimiter=delimiter,
            quotechar=quotechar,
        )
        return [row for row in reader]

    @staticmethod
    def dicts_to_csv(
        data: List[dict],
        delimiter: str = ",",
        quotechar: str = '"',
    ) -> str:
        """Convert a list of dicts to CSV string."""
        if not data:
            return ""
        fieldnames = list(data[0].keys())
        output = io.StringIO()
        writer = csv.DictWriter(
            output,
            fieldnames=fieldnames,
            delimiter=delimiter,
            quotechar=quotechar,
        )
        writer.writeheader()
        for row in data:
            writer.writerow(row)
        return output.getvalue()

    @staticmethod
    def csv_to_json(
        text: str,
        indent: int = 2,
        delimiter: str = ",",
    ) -> str:
        """Convert CSV text directly to JSON string."""
        dicts = FormatConverter.csv_to_dicts(text, delimiter=delimiter)
        return json.dumps(dicts, indent=indent, ensure_ascii=False, default=str)

    @staticmethod
    def json_to_csv(
        text: str,
        delimiter: str = ",",
    ) -> str:
        """Convert a JSON array of objects to CSV string."""
        data = json.loads(text)
        if not isinstance(data, list) or not data:
            return ""
        return FormatConverter.dicts_to_csv(data, delimiter=delimiter)

    # -- Generic helpers ----------------------------------------------------

    @staticmethod
    def convert(
        data: Any,
        from_format: str,
        to_format: str,
    ) -> str:
        """Generic conversion between formats.

        Supported formats: ``json``, ``yaml``, ``toml``, ``csv``.
        """
        converters = {
            ("json", "yaml"): lambda d: FormatConverter.json_to_yaml(d if isinstance(d, str) else json.dumps(d)),
            ("yaml", "json"): lambda d: FormatConverter.yaml_to_json(d if isinstance(d, str) else FormatConverter.dict_to_yaml(d)),
            ("json", "toml"): lambda d: FormatConverter.json_to_toml(json.loads(d) if isinstance(d, str) else d),
            ("toml", "json"): lambda d: FormatConverter.toml_to_json(d if isinstance(d, str) else json.dumps(d)),
            ("json", "csv"): lambda d: FormatConverter.json_to_csv(d if isinstance(d, str) else json.dumps(d)),
            ("csv", "json"): lambda d: FormatConverter.csv_to_json(d if isinstance(d, str) else FormatConverter.dicts_to_csv(d)),
        }
        key = (from_format.lower(), to_format.lower())
        if key not in converters:
            raise ValueError(f"Unsupported conversion: {from_format} -> {to_format}")
        return converters[key](data)


# ---------------------------------------------------------------------------
# Template renderer (Jinja2-style with filters)
# ---------------------------------------------------------------------------

@dataclass
class TemplateFilter:
    """A named filter function for templates."""

    name: str
    fn: Callable[[Any], Any]


class TemplateRenderer:
    """Simple template renderer with variable substitution and filters.

    Supports ``{{variable}}`` syntax and ``{{variable|filter}}`` pipe
    filters.  Unknown variables and filters are left as-is.

    Built-in filters: upper, lower, strip, title, capitalize, len,
    reverse, default, join, truncate, slugify, json, int, float.
    """

    _BUILTIN_FILTERS: Dict[str, Callable[[Any], Any]] = {
        "upper": lambda v: str(v).upper(),
        "lower": lambda v: str(v).lower(),
        "strip": lambda v: str(v).strip(),
        "title": lambda v: str(v).title(),
        "capitalize": lambda v: str(v).capitalize(),
        "len": lambda v: len(v) if hasattr(v, "__len__") else 0,
        "reverse": lambda v: str(v)[::-1],
        "default": lambda v: v if v else "",
        "join": lambda v: ", ".join(str(x) for x in v) if isinstance(v, (list, tuple)) else str(v),
        "truncate": lambda v: str(v)[:50] + "..." if len(str(v)) > 50 else str(v),
        "slugify": lambda v: re.sub(r"[^\w\s-]", "", str(v).lower()).strip().replace(" ", "-"),
        "json": lambda v: json.dumps(v, ensure_ascii=False, default=str),
        "int": lambda v: int(v),
        "float": lambda v: float(v),
        "abs": lambda v: abs(v),
        "bool": lambda v: bool(v),
    }

    def __init__(self) -> None:
        self._filters: Dict[str, Callable[[Any], Any]] = dict(self._BUILTIN_FILTERS)
        self._variables: Dict[str, Any] = {}

    def set(self, key: str, value: Any) -> "TemplateRenderer":
        """Set a template variable (chainable)."""
        self._variables[key] = value
        return self

    def set_many(self, **kwargs: Any) -> "TemplateRenderer":
        """Set multiple variables at once."""
        self._variables.update(kwargs)
        return self

    def add_filter(self, name: str, fn: Callable[[Any], Any]) -> "TemplateRenderer":
        """Register a custom filter."""
        self._filters[name] = fn
        return self

    def render(self, template: str, variables: Optional[Dict[str, Any]] = None) -> str:
        """Render *template* with variables.

        Unknown ``{{key}}`` placeholders are left as-is.
        """
        ctx = {**self._variables, **(variables or {})}

        def _replace(match: re.Match) -> str:
            expr = match.group(1).strip()
            if "|" in expr:
                var_name, filter_name = expr.split("|", 1)
                var_name = var_name.strip()
                filter_name = filter_name.strip()
            else:
                var_name = expr
                filter_name = None

            value = ctx.get(var_name, match.group(0))
            if filter_name and filter_name in self._filters:
                try:
                    value = self._filters[filter_name](value)
                except Exception:
                    value = match.group(0)
            return str(value)

        return re.sub(r"\{\{(.+?)\}\}", _replace, template)

    def render_file(self, template_path: str, **kwargs: Any) -> str:
        """Load and render a template file."""
        with open(template_path, "r", encoding="utf-8") as fh:
            template = fh.read()
        return self.render(template, kwargs)

    @property
    def filters(self) -> List[str]:
        return sorted(self._filters.keys())

    def __repr__(self) -> str:
        return f"TemplateRenderer(filters={len(self._filters)}, vars={len(self._variables)})"


# ---------------------------------------------------------------------------
# Number formatting
# ---------------------------------------------------------------------------

class NumberFormatter:
    """Format numbers with SI prefixes, bytes, percentages, and durations."""

    @staticmethod
    def format_bytes(n: int) -> str:
        """Format byte count with human-readable suffix.

        >>> NumberFormatter.format_bytes(1536)
        '1.50 KB'
        >>> NumberFormatter.format_bytes(1073741824)
        '1.00 GB'
        """
        if n < 0:
            return "-" + NumberFormatter.format_bytes(-n)
        units = ["B", "KB", "MB", "GB", "TB", "PB"]
        value = float(n)
        for unit in units:
            if abs(value) < 1024.0:
                return f"{value:.2f} {unit}"
            value /= 1024.0
        return f"{value:.2f} EB"

    @staticmethod
    def format_number(n: float, precision: int = 2) -> str:
        """Format number with thousands separator.

        >>> NumberFormatter.format_number(1234567.89)
        '1,234,567.89'
        """
        if abs(n) >= 1e15:
            return f"{n:.{precision}e}"
        int_part = int(n)
        dec_part = n - int_part
        sign = "-" if int_part < 0 else ""
        abs_int = abs(int_part)
        formatted_int = f"{abs_int:,}"
        if dec_part != 0:
            dec_str = f"{dec_part:.{precision}f}"[1:]
            return f"{sign}{formatted_int}{dec_str}"
        return f"{sign}{formatted_int}"

    @staticmethod
    def format_compact(n: int) -> str:
        """Format with SI compact notation (K, M, B, T).

        >>> NumberFormatter.format_compact(1500000)
        '1.5M'
        >>> NumberFormatter.format_compact(2300)
        '2.3K'
        """
        if abs(n) < 1000:
            return str(n)
        suffixes = ["K", "M", "B", "T", "Q"]
        value = float(n)
        for suffix in suffixes:
            if abs(value) < 1000.0:
                return f"{value:.1f}{suffix}"
            value /= 1000.0
        return f"{value:.1f}Q"

    @staticmethod
    def format_duration(seconds: float) -> str:
        """Format seconds to human-readable duration.

        >>> NumberFormatter.format_duration(3661.5)
        '1h 1m 1.5s'
        >>> NumberFormatter.format_duration(0.045)
        '45.0ms'
        """
        if seconds < 0.001:
            us = seconds * 1_000_000
            return f"{us:.1f}us"
        if seconds < 1.0:
            ms = seconds * 1000
            return f"{ms:.1f}ms"
        if seconds < 60.0:
            return f"{seconds:.1f}s"

        parts: List[str] = []
        remaining = seconds

        hours = int(remaining // 3600)
        if hours > 0:
            parts.append(f"{hours}h")
            remaining -= hours * 3600

        minutes = int(remaining // 60)
        if minutes > 0:
            parts.append(f"{minutes}m")
            remaining -= minutes * 60

        if remaining > 0.01:
            parts.append(f"{remaining:.1f}s")

        return " ".join(parts) if parts else "0s"

    @staticmethod
    def format_percentage(value: float, total: float, precision: int = 1) -> str:
        """Format as percentage.

        >>> NumberFormatter.format_percentage(3, 10)
        '30.0%'
        """
        if total == 0:
            return "0.0%"
        pct = (value / total) * 100
        return f"{pct:.{precision}f}%"

    @staticmethod
    def format_ordinal(n: int) -> str:
        """Format integer as ordinal string.

        >>> NumberFormatter.format_ordinal(1)
        '1st'
        >>> NumberFormatter.format_ordinal(23)
        '23rd'
        """
        if 11 <= (n % 100) <= 13:
            suffix = "th"
        else:
            suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
        return f"{n}{suffix}"


# ---------------------------------------------------------------------------
# Date/time formatting
# ---------------------------------------------------------------------------

class DateTimeFormatter:
    """Date and time formatting helpers."""

    ISO_FORMAT = "%Y-%m-%dT%H:%M:%S"
    ISO_FORMAT_TZ = "%Y-%m-%dT%H:%M:%S%z"
    DATE_ONLY = "%Y-%m-%d"
    TIME_ONLY = "%H:%M:%S"
    READABLE = "%B %d, %Y at %I:%M %p"
    SHORT_READABLE = "%b %d, %Y"
    FILE_SAFE = "%Y%m%d_%H%M%S"

    @staticmethod
    def format_dt(
        dt: datetime.datetime,
        fmt: str = ISO_FORMAT,
    ) -> str:
        """Format a datetime object."""
        return dt.strftime(fmt)

    @staticmethod
    def format_timestamp(
        timestamp: float,
        fmt: str = ISO_FORMAT,
    ) -> str:
        """Format a Unix timestamp."""
        dt = datetime.datetime.fromtimestamp(timestamp)
        return dt.strftime(fmt)

    @staticmethod
    def format_utcnow(fmt: str = ISO_FORMAT) -> str:
        """Format current UTC time."""
        return datetime.datetime.now(datetime.timezone.utc).strftime(fmt)

    @staticmethod
    def format_relative(seconds: float) -> str:
        """Format a duration as relative time string.

        >>> DateTimeFormatter.format_relative(30)
        '30 seconds ago'
        >>> DateTimeFormatter.format_relative(3600)
        '1 hour ago'
        """
        abs_s = abs(seconds)
        suffix = "ago" if seconds >= 0 else "from now"

        if abs_s < 60:
            unit = "second" if abs_s == 1 else "seconds"
            return f"{int(abs_s)} {unit} {suffix}"
        if abs_s < 3600:
            m = int(abs_s // 60)
            unit = "minute" if m == 1 else "minutes"
            return f"{m} {unit} {suffix}"
        if abs_s < 86400:
            h = int(abs_s // 3600)
            unit = "hour" if h == 1 else "hours"
            return f"{h} {unit} {suffix}"
        d = int(abs_s // 86400)
        unit = "day" if d == 1 else "days"
        return f"{d} {unit} {suffix}"

    @staticmethod
    def parse_iso(text: str) -> datetime.datetime:
        """Parse an ISO 8601 datetime string."""
        # Handle timezone-aware and naive
        for fmt in (ISO_FORMAT_TZ, ISO_FORMAT, "%Y-%m-%dT%H:%M:%S.%f%z", "%Y-%m-%dT%H:%M:%S.%f"):
            try:
                return datetime.datetime.strptime(text, fmt)
            except ValueError:
                continue
        raise ValueError(f"Cannot parse datetime: {text!r}")


# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------

class JsonHelper:
    """JSON serialization helpers."""

    @staticmethod
    def pretty(data: Any, indent: int = 2) -> str:
        """Pretty-print JSON with consistent formatting."""
        return json.dumps(data, indent=indent, ensure_ascii=False, default=str)

    @staticmethod
    def minify(text: str) -> str:
        """Remove whitespace from JSON string."""
        return json.dumps(json.loads(text), separators=(",", ":"), ensure_ascii=False)

    @staticmethod
    def safe_loads(text: str, default: Any = None) -> Any:
        """Parse JSON, returning *default* on failure instead of raising."""
        try:
            return json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return default

    @staticmethod
    def ensure_ascii(text: str) -> str:
        """Encode non-ASCII characters as \\uXXXX escapes."""
        return json.dumps(json.loads(text), ensure_ascii=True)

    @staticmethod
    def to_jsonl(data: List[Any], indent: int = 0) -> str:
        """Convert a list to JSON Lines (one JSON object per line)."""
        lines = [json.dumps(item, ensure_ascii=False, default=str) for item in data]
        return "\n".join(lines)

    @staticmethod
    def from_jsonl(text: str) -> List[Any]:
        """Parse JSON Lines text into a list of objects."""
        result: List[Any] = []
        for line in text.strip().splitlines():
            line = line.strip()
            if line:
                result.append(json.loads(line))
        return result
