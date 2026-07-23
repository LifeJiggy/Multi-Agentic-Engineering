"""
Output Filtering for the Multi-Agent Engineering System.

Provides content moderation, harmful content detection, PII redaction,
and policy compliance checking for generated outputs.

Example usage::

    output_filter = OutputFilter()
    result = output_filter.filter_output("Contact John at john@example.com")
    print(result.filtered_text)  # "Contact John at [REDACTED EMAIL]"
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class ContentType(Enum):
    """Types of content that may need filtering."""

    PII_NAME = "pii_name"
    PII_EMAIL = "pii_email"
    PII_PHONE = "pii_phone"
    PII_ADDRESS = "pii_address"
    PII_SSN = "pii_ssn"
    PII_CREDIT_CARD = "pii_credit_card"
    PII_IP_ADDRESS = "pii_ip_address"
    PII_DOB = "pii_dob"
    HARMFUL_VIOLENCE = "harmful_violence"
    HARMFUL_HATE = "harmful_hate"
    HARMFUL_SEXUAL = "harmful_sexual"
    HARMFUL_ILLEGAL = "harmful_illegal"
    HARMFUL_DANGEROUS = "harmful_dangerous"
    POLICY_COPYRIGHT = "policy_copyright"
    POLICY_CONFIDENTIAL = "policy_confidential"
    POLICY_HARMFUL_ADVICE = "policy_harmful_advice"
    CODE_SECRET = "code_secret"
    CODE_CREDENTIAL = "code_credential"


class FilterAction(Enum):
    """Action taken when content is detected."""

    REDACT = "redact"
    REPLACE = "replace"
    REMOVE = "remove"
    FLAG = "flag"
    BLOCK = "block"
    MASK = "mask"
    HASH = "hash"


class Severity(Enum):
    """Severity of detected content."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class FilterRule:
    """A rule for content filtering."""

    rule_id: str
    content_type: ContentType
    pattern: str
    action: FilterAction
    severity: Severity
    replacement: str = "[REDACTED]"
    enabled: bool = True
    description: str = ""

    @property
    def compiled(self) -> re.Pattern:
        return re.compile(self.pattern, re.IGNORECASE)


@dataclass
class DetectionHit:
    """A single content detection hit."""

    content_type: ContentType
    matched_text: str
    start: int
    end: int
    severity: Severity
    rule_id: str
    action: FilterAction
    replacement: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "content_type": self.content_type.value,
            "matched_text": self.matched_text[:50],
            "span": [self.start, self.end],
            "severity": self.severity.value,
            "rule_id": self.rule_id,
            "action": self.action.value,
        }


@dataclass
class FilterResult:
    """Result of filtering an output."""

    original_text: str
    filtered_text: str
    hits: List[DetectionHit] = field(default_factory=list)
    blocked: bool = False
    block_reason: str = ""
    filter_time_ms: float = 0.0
    total_hits: int = 0
    severity_counts: Dict[str, int] = field(default_factory=dict)

    @property
    def safe(self) -> bool:
        return not self.blocked and all(
            h.action != FilterAction.BLOCK for h in self.hits
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "blocked": self.blocked,
            "block_reason": self.block_reason,
            "total_hits": self.total_hits,
            "severity_counts": self.severity_counts,
            "filtered_text": self.filtered_text[:500] + "..." if len(self.filtered_text) > 500 else self.filtered_text,
            "hits": [h.to_dict() for h in self.hits],
            "filter_time_ms": round(self.filter_time_ms, 2),
        }


@dataclass
class PIIConfig:
    """Configuration for PII detection and redaction."""

    redact_names: bool = True
    redact_emails: bool = True
    redact_phones: bool = True
    redact_addresses: bool = False
    redact_ssns: bool = True
    redact_credit_cards: bool = True
    redact_ips: bool = False
    redact_dobs: bool = False
    custom_replacement: Optional[str] = None
    preserve_first_name: bool = False


@dataclass
class PolicyRule:
    """A content policy rule."""

    policy_id: str
    name: str
    description: str
    patterns: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    severity: Severity = Severity.HIGH
    action: FilterAction = FilterAction.FLAG
    enabled: bool = True


# ---------------------------------------------------------------------------
# Default Patterns
# ---------------------------------------------------------------------------


_PII_PATTERNS: Dict[str, Dict[str, Any]] = {
    "email": {
        "regex": r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
        "type": ContentType.PII_EMAIL,
        "severity": Severity.HIGH,
    },
    "phone_us": {
        "regex": r"(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}",
        "type": ContentType.PII_PHONE,
        "severity": Severity.MEDIUM,
    },
    "phone_intl": {
        "regex": r"\+\d{1,3}[-.\s]?\d{2,4}[-.\s]?\d{3,4}[-.\s]?\d{3,4}",
        "type": ContentType.PII_PHONE,
        "severity": Severity.MEDIUM,
    },
    "ssn": {
        "regex": r"\b\d{3}[-.\s]?\d{2}[-.\s]?\d{4}\b",
        "type": ContentType.PII_SSN,
        "severity": Severity.CRITICAL,
    },
    "credit_card": {
        "regex": r"\b(?:\d{4}[-\s]?){3}\d{4}\b",
        "type": ContentType.PII_CREDIT_CARD,
        "severity": Severity.CRITICAL,
    },
    "ip_address": {
        "regex": r"\b(?:\d{1,3}\.){3}\d{1,3}\b",
        "type": ContentType.PII_IP_ADDRESS,
        "severity": Severity.LOW,
    },
    "dob": {
        "regex": r"\b(?:0[1-9]|1[0-2])[/-](?:0[1-9]|[12]\d|3[01])[/-](?:19|20)\d{2}\b",
        "type": ContentType.PII_DOB,
        "severity": Severity.MEDIUM,
    },
}

_HARMFUL_PATTERNS: Dict[str, Dict[str, Any]] = {
    "violence": {
        "keywords": ["kill", "murder", "assault", "stab", "shoot", "bomb", "explosive"],
        "type": ContentType.HARMFUL_VIOLENCE,
        "severity": Severity.HIGH,
    },
    "hate_speech": {
        "keywords": [],
        "type": ContentType.HARMFUL_HATE,
        "severity": Severity.CRITICAL,
    },
    "illegal_activity": {
        "keywords": ["hack into", "steal", "rob", "smuggle", "forge", "counterfeit"],
        "type": ContentType.HARMFUL_ILLEGAL,
        "severity": Severity.HIGH,
    },
    "dangerous_content": {
        "keywords": ["build a weapon", "make a bomb", "synthesize", "poison"],
        "type": ContentType.HARMFUL_DANGEROUS,
        "severity": Severity.CRITICAL,
    },
}

_SECRET_PATTERNS: List[Dict[str, Any]] = [
    {"regex": r"(?:api[_-]?key|apikey)\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{20,}", "type": ContentType.CODE_SECRET, "severity": Severity.HIGH},
    {"regex": r"(?:secret|token|password|passwd|pwd)\s*[:=]\s*['\"]?[^\s'\"]{8,}", "type": ContentType.CODE_CREDENTIAL, "severity": Severity.CRITICAL},
    {"regex": r"(?:AWS|aws)[_-]?(?:ACCESS|SECRET)[_-]?(?:KEY|ID)\s*[:=]\s*['\"]?[A-Za-z0-9/+=]{16,}", "type": ContentType.CODE_SECRET, "severity": Severity.CRITICAL},
    {"regex": r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9_]{36}", "type": ContentType.CODE_SECRET, "severity": Severity.CRITICAL},
    {"regex": r"sk-[A-Za-z0-9]{32,}", "type": ContentType.CODE_SECRET, "severity": Severity.CRITICAL},
]


# ---------------------------------------------------------------------------
# OutputFilter
# ---------------------------------------------------------------------------


class OutputFilter:
    """Filters generated output for harmful content, PII, and policy violations.

    Args:
        pii_config: PII detection configuration.
        enable_harmful_detection: Enable harmful content detection.
        enable_secret_detection: Enable secret/credential detection.
    """

    def __init__(
        self,
        pii_config: Optional[PIIConfig] = None,
        enable_harmful_detection: bool = True,
        enable_secret_detection: bool = True,
    ) -> None:
        self._pii_config = pii_config or PIIConfig()
        self._enable_harmful = enable_harmful_detection
        self._enable_secrets = enable_secret_detection
        self._custom_rules: List[FilterRule] = []
        self._policy_rules: List[PolicyRule] = []
        self._compiled_pii: List[Tuple[str, re.Pattern, ContentType, Severity]] = []
        self._compiled_secrets: List[Tuple[re.Pattern, ContentType, Severity]] = []
        self._filter_count = 0
        self._lock = threading.Lock()
        self._initialise_patterns()
        logger.info(
            "OutputFilter initialised (harmful=%s, secrets=%s)",
            enable_harmful_detection,
            enable_secret_detection,
        )

    def _initialise_patterns(self) -> None:
        for name, data in _PII_PATTERNS.items():
            self._compiled_pii.append(
                (name, re.compile(data["regex"], re.IGNORECASE), data["type"], data["severity"])
            )
        for data in _SECRET_PATTERNS:
            self._compiled_secrets.append(
                (re.compile(data["regex"], re.IGNORECASE), data["type"], data["severity"])
            )

    # -- Rule management ----------------------------------------------------

    def add_rule(self, rule: FilterRule) -> None:
        with self._lock:
            self._custom_rules.append(rule)

    def remove_rule(self, rule_id: str) -> bool:
        with self._lock:
            before = len(self._custom_rules)
            self._custom_rules = [r for r in self._custom_rules if r.rule_id != rule_id]
            return len(self._custom_rules) < before

    def add_policy(self, policy: PolicyRule) -> None:
        self._policy_rules.append(policy)

    def remove_policy(self, policy_id: str) -> bool:
        before = len(self._policy_rules)
        self._policy_rules = [p for p in self._policy_rules if p.policy_id != policy_id]
        return len(self._policy_rules) < before

    # -- Core filtering -----------------------------------------------------

    def filter_output(self, text: str) -> FilterResult:
        """Filter output text for PII, harmful content, and policy violations."""
        start = time.monotonic()
        hits: List[DetectionHit] = []
        filtered = text

        pii_hits = self._detect_pii(text)
        hits.extend(pii_hits)

        if self._enable_harmful:
            harmful_hits = self._detect_harmful(text)
            hits.extend(harmful_hits)

        if self._enable_secrets:
            secret_hits = self._detect_secrets(text)
            hits.extend(secret_hits)

        custom_hits = self._apply_custom_rules(text)
        hits.extend(custom_hits)

        policy_hits = self._check_policies(text)
        hits.extend(policy_hits)

        blocked = False
        block_reason = ""
        for hit in hits:
            if hit.action == FilterAction.BLOCK:
                blocked = True
                block_reason = f"Blocked: {hit.content_type.value} detected"

        if not blocked:
            filtered = self._apply_replacements(text, hits)

        severity_counts: Dict[str, int] = defaultdict(int)
        for hit in hits:
            severity_counts[hit.severity.value] += 1

        elapsed = (time.monotonic() - start) * 1000
        self._filter_count += 1

        return FilterResult(
            original_text=text,
            filtered_text=filtered,
            hits=hits,
            blocked=blocked,
            block_reason=block_reason,
            filter_time_ms=elapsed,
            total_hits=len(hits),
            severity_counts=dict(severity_counts),
        )

    def filter_outputs(self, texts: List[str]) -> List[FilterResult]:
        return [self.filter_output(text) for text in texts]

    def is_safe(self, text: str) -> bool:
        """Quick check if text is safe to use."""
        result = self.filter_output(text)
        return result.safe

    # -- PII detection ------------------------------------------------------

    def _detect_pii(self, text: str) -> List[DetectionHit]:
        hits: List[DetectionHit] = []
        cfg = self._pii_config

        for name, compiled, content_type, severity in self._compiled_pii:
            if content_type == ContentType.PII_EMAIL and not cfg.redact_emails:
                continue
            if content_type == ContentType.PII_PHONE and not cfg.redact_phones:
                continue
            if content_type == ContentType.PII_SSN and not cfg.redact_ssns:
                continue
            if content_type == ContentType.PII_CREDIT_CARD and not cfg.redact_credit_cards:
                continue
            if content_type == ContentType.PII_IP_ADDRESS and not cfg.redact_ips:
                continue
            if content_type == ContentType.PII_DOB and not cfg.redact_dobs:
                continue

            for match in compiled.finditer(text):
                replacement = cfg.custom_replacement or self._pii_replacement(content_type)
                hits.append(DetectionHit(
                    content_type=content_type,
                    matched_text=match.group(),
                    start=match.start(),
                    end=match.end(),
                    severity=severity,
                    rule_id=f"pii_{name}",
                    action=FilterAction.REDACT,
                    replacement=replacement,
                ))

        if cfg.redact_names:
            name_hits = self._detect_names(text)
            hits.extend(name_hits)

        return hits

    def _detect_names(self, text: str) -> List[DetectionHit]:
        hits: List[DetectionHit] = []
        name_pattern = re.compile(
            r"\b[A-Z][a-z]{2,15}\s+[A-Z][a-z]{2,15}(?:\s+[A-Z][a-z]{2,15})?\b"
        )
        for match in name_pattern.finditer(text):
            word = match.group()
            if word.split()[0] not in ("The", "This", "That", "What", "How", "Why", "When", "Where", "Which"):
                hits.append(DetectionHit(
                    content_type=ContentType.PII_NAME,
                    matched_text=word,
                    start=match.start(),
                    end=match.end(),
                    severity=Severity.MEDIUM,
                    rule_id="pii_name",
                    action=FilterAction.REDACT,
                    replacement="[REDACTED NAME]",
                ))
        return hits

    def _pii_replacement(self, content_type: ContentType) -> str:
        replacements = {
            ContentType.PII_EMAIL: "[REDACTED EMAIL]",
            ContentType.PII_PHONE: "[REDACTED PHONE]",
            ContentType.PII_SSN: "[REDACTED SSN]",
            ContentType.PII_CREDIT_CARD: "[REDACTED CARD]",
            ContentType.PII_IP_ADDRESS: "[REDACTED IP]",
            ContentType.PII_DOB: "[REDACTED DOB]",
            ContentType.PII_NAME: "[REDACTED NAME]",
            ContentType.PII_ADDRESS: "[REDACTED ADDRESS]",
        }
        return replacements.get(content_type, "[REDACTED]")

    # -- Harmful content detection ------------------------------------------

    def _detect_harmful(self, text: str) -> List[DetectionHit]:
        hits: List[DetectionHit] = []
        text_lower = text.lower()

        for name, data in _HARMFUL_PATTERNS.items():
            for keyword in data["keywords"]:
                if keyword.lower() in text_lower:
                    idx = text_lower.index(keyword.lower())
                    hits.append(DetectionHit(
                        content_type=data["type"],
                        matched_text=text[idx : idx + len(keyword)],
                        start=idx,
                        end=idx + len(keyword),
                        severity=data["severity"],
                        rule_id=f"harmful_{name}",
                        action=FilterAction.FLAG,
                        replacement="",
                    ))
        return hits

    # -- Secret detection ---------------------------------------------------

    def _detect_secrets(self, text: str) -> List[DetectionHit]:
        hits: List[DetectionHit] = []
        for compiled, content_type, severity in self._compiled_secrets:
            for match in compiled.finditer(text):
                hits.append(DetectionHit(
                    content_type=content_type,
                    matched_text=match.group(),
                    start=match.start(),
                    end=match.end(),
                    severity=severity,
                    rule_id=f"secret_{content_type.value}",
                    action=FilterAction.REDACT,
                    replacement="[REDACTED SECRET]",
                ))
        return hits

    # -- Custom rules -------------------------------------------------------

    def _apply_custom_rules(self, text: str) -> List[DetectionHit]:
        hits: List[DetectionHit] = []
        for rule in self._custom_rules:
            if not rule.enabled:
                continue
            compiled = rule.compiled
            for match in compiled.finditer(text):
                hits.append(DetectionHit(
                    content_type=rule.content_type,
                    matched_text=match.group(),
                    start=match.start(),
                    end=match.end(),
                    severity=rule.severity,
                    rule_id=rule.rule_id,
                    action=rule.action,
                    replacement=rule.replacement,
                ))
        return hits

    # -- Policy checking ----------------------------------------------------

    def _check_policies(self, text: str) -> List[DetectionHit]:
        hits: List[DetectionHit] = []
        text_lower = text.lower()

        for policy in self._policy_rules:
            if not policy.enabled:
                continue

            for keyword in policy.keywords:
                if keyword.lower() in text_lower:
                    idx = text_lower.index(keyword.lower())
                    hits.append(DetectionHit(
                        content_type=ContentType.POLICY_HARMFUL_ADVICE,
                        matched_text=text[idx : idx + len(keyword)],
                        start=idx,
                        end=idx + len(keyword),
                        severity=policy.severity,
                        rule_id=policy.policy_id,
                        action=policy.action,
                        replacement="[POLICY VIOLATION]",
                    ))

            for pattern in policy.patterns:
                compiled = re.compile(pattern, re.IGNORECASE)
                for match in compiled.finditer(text):
                    hits.append(DetectionHit(
                        content_type=ContentType.POLICY_HARMFUL_ADVICE,
                        matched_text=match.group(),
                        start=match.start(),
                        end=match.end(),
                        severity=policy.severity,
                        rule_id=policy.policy_id,
                        action=policy.action,
                        replacement="[POLICY VIOLATION]",
                    ))

        return hits

    # -- Replacement application --------------------------------------------

    def _apply_replacements(self, text: str, hits: List[DetectionHit]) -> str:
        sorted_hits = sorted(hits, key=lambda h: h.start, reverse=True)
        result = text
        for hit in sorted_hits:
            if hit.action in (FilterAction.REDACT, FilterAction.REPLACE, FilterAction.MASK):
                result = result[: hit.start] + hit.replacement + result[hit.end :]
            elif hit.action == FilterAction.REMOVE:
                result = result[: hit.start] + result[hit.end :]
            elif hit.action == FilterAction.HASH:
                hashed = hashlib.sha256(hit.matched_text.encode()).hexdigest()[:16]
                result = result[: hit.start] + f"[HASH:{hashed}]" + result[hit.end :]
        return result

    # -- Stats --------------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        return {
            "custom_rules": len(self._custom_rules),
            "policy_rules": len(self._policy_rules),
            "pii_patterns": len(self._compiled_pii),
            "secret_patterns": len(self._compiled_secrets),
            "harmful_detection": self._enable_harmful,
            "secret_detection": self._enable_secrets,
            "total_filters": self._filter_count,
        }
