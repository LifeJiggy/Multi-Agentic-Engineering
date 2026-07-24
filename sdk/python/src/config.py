"""Configuration management for the Multi-Agent Engineering System SDK.

Provides a layered configuration system that loads settings from multiple
sources (constructor arguments, environment variables, JSON/YAML files) with
validation and a fluent builder pattern.

Usage::

    from multi_agent.config import SDKConfig, ConfigBuilder, Environment

    # Direct construction
    config = SDKConfig(
        base_url="https://api.example.com",
        api_key="sk-...",
        timeout=30.0,
    )

    # From environment variables
    config = SDKConfig.from_env()

    # From file
    config = SDKConfig.from_file("sdk-config.json")

    # Fluent builder
    config = (
        ConfigBuilder()
        .set_base_url("https://api.example.com")
        .set_api_key("sk-...")
        .set_timeout(30.0)
        .set_environment(Environment.PRODUCTION)
        .build()
    )
"""

from __future__ import annotations

import enum
import json
import logging
import os
from pathlib import Path
from typing import Any, Self

logger = logging.getLogger("multi_agent.config")


# ---------------------------------------------------------------------------
# Environment enum
# ---------------------------------------------------------------------------

class Environment(str, enum.Enum):
    """Deployment environment.

    Used to select environment-specific defaults (base URLs, timeouts, etc.).
    """

    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"
    TESTING = "testing"

    @property
    def default_base_url(self) -> str:
        """Default API base URL for this environment."""
        _urls: dict[str, str] = {
            "development": "http://localhost:8000",
            "staging": "https://staging-api.example.com",
            "production": "https://api.example.com",
            "testing": "http://localhost:8000",
        }
        return _urls[self.value]

    @property
    def default_timeout(self) -> float:
        """Default request timeout (seconds) for this environment."""
        _timeouts: dict[str, float] = {
            "development": 60.0,
            "staging": 30.0,
            "production": 30.0,
            "testing": 10.0,
        }
        return _timeouts[self.value]

    @property
    def default_max_retries(self) -> int:
        """Default max retries for this environment."""
        _retries: dict[str, int] = {
            "development": 1,
            "staging": 3,
            "production": 3,
            "testing": 0,
        }
        return _retries[self.value]

    @property
    def default_verify_ssl(self) -> bool:
        """Whether to verify SSL certificates."""
        return self is not Environment.DEVELOPMENT


# ---------------------------------------------------------------------------
# Configuration dataclass
# ---------------------------------------------------------------------------

class SDKConfig:
    """Immutable SDK configuration.

    Holds all settings needed to initialize a client.  Use the constructor
    for simple cases, or :meth:`from_env` / :meth:`from_file` for
    environment-driven setups.

    Attributes:
        base_url: API server base URL.
        api_key: API key for authentication.
        timeout: Default request timeout in seconds.
        max_retries: Maximum number of retries for transient errors.
        retry_backoff: Initial backoff delay in seconds.
        environment: Deployment environment.
        verify_ssl: Whether to verify SSL certificates.
        user_agent: Custom User-Agent string.
        default_headers: Headers added to every request.
        log_level: Logging level for the SDK logger.
        proxy_url: Optional HTTP proxy URL.
        ca_bundle: Optional path to a custom CA bundle.
    """

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        retry_backoff: float | None = None,
        environment: Environment | str | None = None,
        verify_ssl: bool | None = None,
        user_agent: str | None = None,
        default_headers: dict[str, str] | None = None,
        log_level: str | None = None,
        proxy_url: str | None = None,
        ca_bundle: str | Path | None = None,
    ) -> None:
        # Resolve environment
        if environment is None:
            env_str = os.environ.get("MULTI_AGENT_ENVIRONMENT", "production")
            environment = Environment(env_str)
        elif isinstance(environment, str):
            environment = Environment(environment)

        self.environment = environment

        # Apply environment defaults, then overrides
        self.base_url = (
            (base_url or os.environ.get("MULTI_AGENT_BASE_URL") or environment.default_base_url)
            .rstrip("/")
        )
        self.api_key = api_key or os.environ.get("MULTI_AGENT_API_KEY")
        self.timeout = float(
            timeout
            or os.environ.get("MULTI_AGENT_TIMEOUT")
            or environment.default_timeout
        )
        self.max_retries = int(
            max_retries
            if max_retries is not None
            else int(os.environ.get("MULTI_AGENT_MAX_RETRIES", environment.default_max_retries))
        )
        self.retry_backoff = float(
            retry_backoff
            if retry_backoff is not None
            else float(os.environ.get("MULTI_AGENT_RETRY_BACKOFF", 0.5))
        )
        self.verify_ssl = (
            verify_ssl
            if verify_ssl is not None
            else os.environ.get("MULTI_AGENT_VERIFY_SSL", "true").lower() in ("true", "1", "yes")
        )
        self.user_agent = user_agent or os.environ.get(
            "MULTI_AGENT_USER_AGENT", "multi-agent-sdk-python/0.1.0"
        )
        self.default_headers = default_headers or {}
        self.log_level = log_level or os.environ.get("MULTI_AGENT_LOG_LEVEL", "WARNING")
        self.proxy_url = proxy_url or os.environ.get("MULTI_AGENT_PROXY_URL")
        self.ca_bundle = ca_bundle or os.environ.get("MULTI_AGENT_CA_BUNDLE")

    # -- Class methods for loading ------------------------------------------

    @classmethod
    def from_env(cls) -> SDKConfig:
        """Create a configuration from environment variables.

        Reads all ``MULTI_AGENT_*`` environment variables and uses
        environment-specific defaults for any unset values.

        Environment variables:
            MULTI_AGENT_BASE_URL: API server URL.
            MULTI_AGENT_API_KEY: API key.
            MULTI_AGENT_TIMEOUT: Request timeout (seconds).
            MULTI_AGENT_MAX_RETRIES: Max retry count.
            MULTI_AGENT_RETRY_BACKOFF: Initial backoff (seconds).
            MULTI_AGENT_ENVIRONMENT: Environment name.
            MULTI_AGENT_VERIFY_SSL: SSL verification flag.
            MULTI_AGENT_USER_AGENT: Custom User-Agent.
            MULTI_AGENT_LOG_LEVEL: Logging level.
            MULTI_AGENT_PROXY_URL: HTTP proxy URL.
            MULTI_AGENT_CA_BUNDLE: Custom CA bundle path.

        Returns:
            A fully populated :class:`SDKConfig`.
        """
        return cls()

    @classmethod
    def from_file(cls, path: str | Path) -> SDKConfig:
        """Load configuration from a JSON or YAML file.

        The file may contain any of the attributes listed in :class:`SDKConfig`.
        Unknown keys are silently ignored.

        Args:
            path: Path to the configuration file.

        Returns:
            A fully populated :class:`SDKConfig`.

        Raises:
            FileNotFoundError: If the file does not exist.
            ValueError: If the file content is invalid.
        """
        config_path = Path(path)
        if not config_path.exists():
            raise FileNotFoundError(f"Config file not found: {config_path}")

        raw_text = config_path.read_text(encoding="utf-8")

        if config_path.suffix in (".yaml", ".yml"):
            data = _parse_yaml(raw_text)
        else:
            try:
                data = json.loads(raw_text)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON in config file: {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError(f"Config file must contain a JSON/YAML object, got {type(data).__name__}")

        # Map file keys to constructor kwargs
        kwargs: dict[str, Any] = {}
        _key_map: dict[str, str] = {
            "base_url": "base_url",
            "api_key": "api_key",
            "timeout": "timeout",
            "max_retries": "max_retries",
            "retry_backoff": "retry_backoff",
            "environment": "environment",
            "verify_ssl": "verify_ssl",
            "user_agent": "user_agent",
            "default_headers": "default_headers",
            "log_level": "log_level",
            "proxy_url": "proxy_url",
            "ca_bundle": "ca_bundle",
        }
        for raw_key, kwarg_key in _key_map.items():
            if raw_key in data:
                kwargs[kwarg_key] = data[raw_key]

        return cls(**kwargs)

    # -- Serialization ------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """Serialize the configuration to a JSON-friendly dict.

        Sensitive fields (api_key) are masked in the output.

        Returns:
            A dict suitable for ``json.dumps()``.
        """
        return {
            "base_url": self.base_url,
            "api_key": _mask_secret(self.api_key) if self.api_key else None,
            "timeout": self.timeout,
            "max_retries": self.max_retries,
            "retry_backoff": self.retry_backoff,
            "environment": self.environment.value,
            "verify_ssl": self.verify_ssl,
            "user_agent": self.user_agent,
            "default_headers": self.default_headers,
            "log_level": self.log_level,
            "proxy_url": self.proxy_url,
            "ca_bundle": str(self.ca_bundle) if self.ca_bundle else None,
        }

    def to_dict_raw(self) -> dict[str, Any]:
        """Serialize without masking secrets. Use with caution."""
        d = self.to_dict()
        if self.api_key:
            d["api_key"] = self.api_key
        return d

    def save(self, path: str | Path) -> None:
        """Write the configuration to a JSON file.

        Args:
            path: Destination file path.
        """
        config_path = Path(path)
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            json.dumps(self.to_dict(), indent=2, default=str),
            encoding="utf-8",
        )
        logger.info("Configuration saved to %s", config_path)

    # -- Copy / merge -------------------------------------------------------

    def copy(self, **overrides: Any) -> SDKConfig:
        """Return a new config with the given fields overridden.

        Args:
            **overrides: Fields to override (same names as constructor args).

        Returns:
            A new :class:`SDKConfig` instance.
        """
        current = self.to_dict_raw()
        # Un-mask api_key if it wasn't overridden
        if "api_key" not in overrides and self.api_key:
            current["api_key"] = self.api_key
        current.update(overrides)
        return SDKConfig(**current)

    def __repr__(self) -> str:
        return (
            f"SDKConfig(base_url={self.base_url!r}, "
            f"environment={self.environment.value!r}, "
            f"timeout={self.timeout}, "
            f"max_retries={self.max_retries})"
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, SDKConfig):
            return NotImplemented
        return self.to_dict_raw() == other.to_dict_raw()


# ---------------------------------------------------------------------------
# Config validator
# ---------------------------------------------------------------------------

class ConfigValidator:
    """Validates an :class:`SDKConfig` and reports issues.

    Usage::

        validator = ConfigValidator()
        errors = validator.validate(config)
        if errors:
            for err in errors:
                print(f"Config error: {err}")
    """

    def validate(self, config: SDKConfig) -> list[str]:
        """Validate the configuration and return a list of error messages.

        An empty list means the configuration is valid.

        Args:
            config: The configuration to validate.

        Returns:
            List of human-readable error messages.
        """
        errors: list[str] = []

        if not config.base_url:
            errors.append("base_url is required")
        elif not config.base_url.startswith(("http://", "https://")):
            errors.append(f"base_url must start with http:// or https://, got: {config.base_url}")

        if not config.api_key:
            errors.append("api_key is required")

        if config.timeout <= 0:
            errors.append(f"timeout must be positive, got: {config.timeout}")
        elif config.timeout > 600:
            errors.append(f"timeout exceeds maximum (600s), got: {config.timeout}")

        if config.max_retries < 0:
            errors.append(f"max_retries must be >= 0, got: {config.max_retries}")
        elif config.max_retries > 10:
            errors.append(f"max_retries exceeds maximum (10), got: {config.max_retries}")

        if config.retry_backoff < 0:
            errors.append(f"retry_backoff must be >= 0, got: {config.retry_backoff}")
        elif config.retry_backoff > 30:
            errors.append(f"retry_backoff exceeds maximum (30s), got: {config.retry_backoff}")

        if config.proxy_url and not config.proxy_url.startswith(("http://", "https://", "socks")):
            errors.append(f"proxy_url has invalid scheme: {config.proxy_url}")

        if config.ca_bundle:
            ca_path = Path(config.ca_bundle)
            if not ca_path.exists():
                errors.append(f"ca_bundle path does not exist: {ca_path}")

        return errors

    def validate_or_raise(self, config: SDKConfig) -> None:
        """Validate and raise :class:`ValueError` if any errors are found.

        Args:
            config: The configuration to validate.

        Raises:
            ValueError: If validation fails.
        """
        errors = self.validate(config)
        if errors:
            raise ValueError(
                f"Invalid SDK configuration ({len(errors)} error(s)): "
                + "; ".join(errors)
            )


# ---------------------------------------------------------------------------
# Config builder (fluent pattern)
# ---------------------------------------------------------------------------

class ConfigBuilder:
    """Fluent builder for :class:`SDKConfig`.

    Accumulates settings and produces a validated config on :meth:`build`.

    Example::

        config = (
            ConfigBuilder()
            .set_base_url("https://api.example.com")
            .set_api_key("sk-...")
            .set_timeout(30.0)
            .set_environment(Environment.PRODUCTION)
            .set_max_retries(3)
            .build()
        )
    """

    def __init__(self) -> None:
        self._kwargs: dict[str, Any] = {}
        self._validate_on_build: bool = True

    def set_base_url(self, value: str) -> Self:
        """Set the API server base URL."""
        self._kwargs["base_url"] = value
        return self

    def set_api_key(self, value: str) -> Self:
        """Set the API key for authentication."""
        self._kwargs["api_key"] = value
        return self

    def set_timeout(self, value: float) -> Self:
        """Set the default request timeout in seconds."""
        self._kwargs["timeout"] = value
        return self

    def set_max_retries(self, value: int) -> Self:
        """Set the maximum number of retries for transient errors."""
        self._kwargs["max_retries"] = value
        return self

    def set_retry_backoff(self, value: float) -> Self:
        """Set the initial backoff delay in seconds."""
        self._kwargs["retry_backoff"] = value
        return self

    def set_environment(self, value: Environment | str) -> Self:
        """Set the deployment environment."""
        self._kwargs["environment"] = value
        return self

    def set_verify_ssl(self, value: bool) -> Self:
        """Enable or disable SSL certificate verification."""
        self._kwargs["verify_ssl"] = value
        return self

    def set_user_agent(self, value: str) -> Self:
        """Set a custom User-Agent string."""
        self._kwargs["user_agent"] = value
        return self

    def set_default_headers(self, value: dict[str, str]) -> Self:
        """Set headers included in every request."""
        self._kwargs["default_headers"] = value
        return self

    def set_log_level(self, value: str) -> Self:
        """Set the SDK logging level."""
        self._kwargs["log_level"] = value
        return self

    def set_proxy_url(self, value: str) -> Self:
        """Set an HTTP proxy URL."""
        self._kwargs["proxy_url"] = value
        return self

    def set_ca_bundle(self, value: str | Path) -> Self:
        """Set a custom CA bundle path."""
        self._kwargs["ca_bundle"] = value
        return self

    def set_validate_on_build(self, value: bool) -> Self:
        """Enable or disable validation when :meth:`build` is called."""
        self._validate_on_build = value
        return self

    def from_env(self) -> Self:
        """Pre-populate from environment variables.

        Any subsequently called ``set_*`` methods will override
        environment-derived values.
        """
        env_config = SDKConfig.from_env()
        for key, value in env_config.to_dict_raw().items():
            if value is not None and key not in self._kwargs:
                self._kwargs[key] = value
        return self

    def from_file(self, path: str | Path) -> Self:
        """Pre-populate from a JSON/YAML config file.

        Any subsequently called ``set_*`` methods will override
        file-derived values.
        """
        file_config = SDKConfig.from_file(path)
        for key, value in file_config.to_dict_raw().items():
            if value is not None and key not in self._kwargs:
                self._kwargs[key] = value
        return self

    def build(self) -> SDKConfig:
        """Build and return the configuration.

        If validation is enabled (default), the config is validated before
        returning.

        Returns:
            A fully populated :class:`SDKConfig`.

        Raises:
            ValueError: If validation fails.
        """
        config = SDKConfig(**self._kwargs)
        if self._validate_on_build:
            ConfigValidator().validate_or_raise(config)
        return config

    def build_unvalidated(self) -> SDKConfig:
        """Build without validation."""
        return SDKConfig(**self._kwargs)

    def __repr__(self) -> str:
        keys = list(self._kwargs.keys())
        return f"ConfigBuilder(keys={keys!r})"


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _parse_yaml(text: str) -> dict[str, Any]:
    """Parse YAML text, falling back to a basic implementation if PyYAML is unavailable."""
    try:
        import yaml  # type: ignore[import-untyped]
        result = yaml.safe_load(text)
        if not isinstance(result, dict):
            raise ValueError(f"YAML root must be a mapping, got {type(result).__name__}")
        return result
    except ImportError:
        # Minimal YAML-like parser for simple flat key: value files
        data: dict[str, Any] = {}
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if ":" not in line:
                continue
            key, _, value = line.partition(":")
            key = key.strip()
            value = value.strip()
            # Remove surrounding quotes
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                value = value[1:-1]
            # Type coercion
            if value.lower() in ("true", "yes"):
                data[key] = True
            elif value.lower() in ("false", "no"):
                data[key] = False
            elif value.replace(".", "", 1).replace("-", "", 1).isdigit():
                data[key] = float(value) if "." in value else int(value)
            else:
                data[key] = value
        return data


def _mask_secret(value: str | None) -> str | None:
    """Mask a secret value, showing only the first and last 4 characters."""
    if value is None:
        return None
    if len(value) <= 8:
        return value[:2] + "***"
    return value[:4] + "***" + value[-4:]


__all__ = [
    "Environment",
    "SDKConfig",
    "ConfigValidator",
    "ConfigBuilder",
]
