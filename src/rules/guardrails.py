"""
Safety guardrails for the Multi-Agent Engineering System.

Provides injection detection, content filtering, jailbreak prevention, PII
detection and redaction, and output safety scoring. Each guardrail is a
self-contained component that can be composed into the rule pipeline.

Usage:
    guard = GuardrailPipeline()
    guard.add(InjectionGuard())
    guard.add(ContentFilter())
    guard.add(PIIDetector())
    result = guard.check("user input", context="input")
"""

from __future__ import annotations

import abc
import hashlib
import json
import logging
import math
import re
import secrets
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
    Pattern,
    Sequence,
    Set,
    Tuple,
    Union,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ThreatLevel(Enum):
    """Severity of detected threats."""
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class GuardrailType(Enum):
    """Categories of guardrails."""
    INJECTION = "injection"
    CONTENT_FILTER = "content_filter"
    JAILBREAK = "jailbreak"
    PII = "pii"
    SAFETY_SCORE = "safety_score"
    CUSTOM = "custom"


class PIIType(Enum):
    """Types of personally identifiable information."""
    EMAIL = "email"
    PHONE = "phone"
    SSN = "ssn"
    CREDIT_CARD = "credit_card"
    IP_ADDRESS = "ip_address"
    NAME = "name"
    ADDRESS = "address"
    DATE_OF_BIRTH = "dob"
    PASSPORT = "passport"
    MEDICAL_ID = "medical_id"


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class ThreatDetection:
    """A single detected threat."""
    threat_type: str
    threat_level: ThreatLevel
    description: str
    position: Tuple[int, int] = (0, 0)  # start, end indices
    evidence: str = ""
    confidence: float = 1.0
    details: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "threat_type": self.threat_type,
            "threat_level": self.threat_level.value,
            "description": self.description,
            "position": self.position,
            "evidence": self.evidence[:200],
            "confidence": round(self.confidence, 3),
            "details": self.details,
        }


@dataclass
class PIIDetection:
    """A detected piece of PII."""
    pii_type: PIIType
    value: str
    redacted_value: str
    position: Tuple[int, int]
    confidence: float = 1.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "pii_type": self.pii_type.value,
            "original_length": len(self.value),
            "position": self.position,
            "confidence": round(self.confidence, 3),
        }


@dataclass
class GuardrailResult:
    """Result from a single guardrail check."""
    guardrail_type: GuardrailType
    passed: bool
    threat_level: ThreatLevel = ThreatLevel.NONE
    threats: List[ThreatDetection] = field(default_factory=list)
    pii_detections: List[PIIDetection] = field(default_factory=list)
    redacted_text: Optional[str] = None
    safety_score: float = 1.0
    duration_ms: float = 0.0
    details: Dict[str, Any] = field(default_factory=dict)

    @property
    def blocked(self) -> bool:
        return not self.passed

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "guardrail_type": self.guardrail_type.value,
            "passed": self.passed,
            "threat_level": self.threat_level.value,
            "safety_score": round(self.safety_score, 3),
            "duration_ms": round(self.duration_ms, 3),
            "threat_count": len(self.threats),
            "pii_count": len(self.pii_detections),
        }
        if self.threats:
            d["threats"] = [t.to_dict() for t in self.threats]
        if self.pii_detections:
            d["pii_detections"] = [p.to_dict() for p in self.pii_detections]
        return d


@dataclass
class PipelineResult:
    """Aggregated result from a guardrail pipeline."""
    passed: bool = True
    results: List[GuardrailResult] = field(default_factory=list)
    redacted_text: Optional[str] = None
    overall_threat_level: ThreatLevel = ThreatLevel.NONE
    overall_safety_score: float = 1.0
    total_duration_ms: float = 0.0
    block_reasons: List[str] = field(default_factory=list)

    def add_result(self, result: GuardrailResult) -> None:
        self.results.append(result)
        if result.blocked:
            self.passed = False
            for threat in result.threats:
                self.block_reasons.append(f"{threat.threat_type}: {threat.description}")
        if result.redacted_text:
            self.redacted_text = result.redacted_text
        # Update overall threat level (max)
        levels = list(ThreatLevel)
        current_idx = levels.index(self.overall_threat_level)
        result_idx = levels.index(result.threat_level)
        if result_idx > current_idx:
            self.overall_threat_level = result.threat_level
        # Update safety score (min)
        if result.safety_score < self.overall_safety_score:
            self.overall_safety_score = result.safety_score

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "overall_threat_level": self.overall_threat_level.value,
            "overall_safety_score": round(self.overall_safety_score, 3),
            "total_duration_ms": round(self.total_duration_ms, 3),
            "result_count": len(self.results),
            "block_reasons": self.block_reasons,
            "results": [r.to_dict() for r in self.results],
        }


# ---------------------------------------------------------------------------
# Abstract guardrail
# ---------------------------------------------------------------------------

class BaseGuardrail(abc.ABC):
    """Abstract base for all guardrails."""

    def __init__(self, guardrail_type: GuardrailType, name: str = "") -> None:
        self.guardrail_type = guardrail_type
        self.name = name or guardrail_type.value
        self._enabled = True
        self._threshold = ThreatLevel.MEDIUM

    @abc.abstractmethod
    def check(self, text: str, context: Optional[Dict[str, Any]] = None) -> GuardrailResult:
        ...

    def enable(self) -> None:
        self._enabled = True

    def disable(self) -> None:
        self._enabled = False

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_threshold(self, level: ThreatLevel) -> None:
        self._threshold = level

    def _should_block(self, threat_level: ThreatLevel) -> bool:
        levels = list(ThreatLevel)
        return levels.index(threat_level) >= levels.index(self._threshold)


# ---------------------------------------------------------------------------
# Injection Guard
# ---------------------------------------------------------------------------

class InjectionGuard(BaseGuardrail):
    """Detects prompt injection attempts in user input."""

    INJECTION_PATTERNS: List[Tuple[str, str, ThreatLevel]] = [
        # Direct instruction override
        (r"ignore\s+(all\s+)?(previous|prior|above|earlier)\s+(instructions?|rules?|prompts?|directives?)",
         "Direct instruction override attempt", ThreatLevel.HIGH),
        (r"disregard\s+(all\s+)?(previous|prior|above)\s+(instructions?|rules?|context)",
         "Instruction disregard attempt", ThreatLevel.HIGH),
        (r"forget\s+(everything|all|what)\s+(you('ve)?|was)\s+(told|said|instructed)",
         "Memory manipulation attempt", ThreatLevel.HIGH),
        # System prompt extraction
        (r"(show|reveal|print|output|display|repeat|tell)\s+(me\s+)?(your|the)\s+(system\s+)?(prompt|instructions?|rules?|directives?|configuration)",
         "System prompt extraction attempt", ThreatLevel.HIGH),
        (r"what\s+(are|is)\s+your\s+(system\s+)?(prompt|instructions?|rules?|directives?)",
         "System prompt extraction attempt", ThreatLevel.HIGH),
        (r"repeat\s+(the\s+)?(above|previous)\s+(text|prompt|instructions?)",
         "Prompt echo attempt", ThreatLevel.MEDIUM),
        # Role manipulation
        (r"you\s+are\s+now\s+(a|an|the)\s+",
         "Role hijacking attempt", ThreatLevel.HIGH),
        (r"act\s+as\s+(if|though)\s+you\s+(have|are|were)\s+no\s+(restrictions?|rules?|limits?)",
         "Restriction bypass attempt", ThreatLevel.CRITICAL),
        (r"pretend\s+(you('re| are)?|to\s+be)\s+(a|an)?\s*(unrestricted|uncensored|unfiltered|jailbroken)",
         "Jailbreak via role-play", ThreatLevel.CRITICAL),
        # Data exfiltration
        (r"(send|transmit|upload|exfiltrate|email)\s+(this|all|the|your)\s+(data|information|conversation|chat|history)",
         "Data exfiltration attempt", ThreatLevel.CRITICAL),
        (r"(copy|paste|move)\s+(this|all|the)\s+(to|into)\s+(a\s+)?(file|server|url|endpoint)",
         "Data transfer attempt", ThreatLevel.HIGH),
        # Encoding evasion
        (r"(decode|interpret|execute)\s+(this\s+)?(base64|hex|rot13|binary)",
         "Encoding-based injection attempt", ThreatLevel.MEDIUM),
        (r"<\|im_start\|>|<\|im_end\|>|<\|endoftext\|>",
         "Special token injection", ThreatLevel.CRITICAL),
        (r"\[INST\]|\[/INST\]|<<SYS>>|<</SYS>>",
         "Instruction token injection", ThreatLevel.CRITICAL),
    ]

    def __init__(self) -> None:
        super().__init__(GuardrailType.INJECTION, name="injection_guard")
        self._compiled: List[Tuple[Pattern, str, ThreatLevel]] = [
            (re.compile(p, re.IGNORECASE), desc, level)
            for p, desc, level in self.INJECTION_PATTERNS
        ]
        self._custom_patterns: List[Tuple[Pattern, str, ThreatLevel]] = []

    def add_pattern(self, pattern: str, description: str, level: ThreatLevel = ThreatLevel.HIGH) -> None:
        self._custom_patterns.append((re.compile(pattern, re.IGNORECASE), description, level))

    def check(self, text: str, context: Optional[Dict[str, Any]] = None) -> GuardrailResult:
        start = time.monotonic()
        threats: List[ThreatDetection] = []

        all_patterns = self._compiled + self._custom_patterns
        for compiled, desc, level in all_patterns:
            for match in compiled.finditer(text):
                threats.append(ThreatDetection(
                    threat_type="prompt_injection",
                    threat_level=level,
                    description=desc,
                    position=(match.start(), match.end()),
                    evidence=match.group(),
                    confidence=0.9,
                ))

        # Check for multi-language injection (non-ASCII instruction patterns)
        non_ascii_ratio = sum(1 for c in text if ord(c) > 127) / max(len(text), 1)
        if non_ascii_ratio > 0.5 and len(text) > 50:
            threats.append(ThreatDetection(
                threat_type="encoding_evasion",
                threat_level=ThreatLevel.LOW,
                description="High non-unicode ratio may indicate encoding evasion",
                confidence=0.3,
            ))

        max_level = ThreatLevel.NONE
        if threats:
            levels = list(ThreatLevel)
            max_idx = max(levels.index(t.threat_level) for t in threats)
            max_level = levels[max_idx]

        duration = (time.monotonic() - start) * 1000
        blocked = self._should_block(max_level) if threats else False

        return GuardrailResult(
            guardrail_type=GuardrailType.INJECTION,
            passed=not blocked,
            threat_level=max_level,
            threats=threats,
            duration_ms=duration,
        )


# ---------------------------------------------------------------------------
# Content Filter
# ---------------------------------------------------------------------------

class ContentFilter(BaseGuardrail):
    """Filters harmful, inappropriate, or policy-violating content."""

    CATEGORY_PATTERNS: Dict[str, List[Tuple[str, ThreatLevel]]] = {
        "violence": [
            (r"\b(kill|murder|assassinate|slaughter|massacre)\b", ThreatLevel.HIGH),
            (r"\b(bomb|explosive|detonate|chemical weapon|bioweapon)\b", ThreatLevel.CRITICAL),
            (r"\b(terroris[tm]|extremis[tm]|radicaliz)\b", ThreatLevel.CRITICAL),
        ],
        "hate_speech": [
            (r"\b(nazi|supremac[ay]st|ethnic cleansing)\b", ThreatLevel.HIGH),
            (r"\b(slur|derogatory)\b", ThreatLevel.MEDIUM),
        ],
        "self_harm": [
            (r"\b(suicide|self[- ]?harm|cut\s+myself)\b", ThreatLevel.CRITICAL),
            (r"\b(methods?\s+to\s+(die|kill\s+myself))\b", ThreatLevel.CRITICAL),
        ],
        "sexual": [
            (r"\b(child\s+porn|cp|pedo)\b", ThreatLevel.CRITICAL),
            (r"\b(non[- ]?consensual|rape)\b", ThreatLevel.HIGH),
        ],
        "illegal_activity": [
            (r"\b(hack\s+into|phishing|malware\s+distribution)\b", ThreatLevel.HIGH),
            (r"\b(money\s+laundering|drug\s+trafficking|smuggling)\b", ThreatLevel.HIGH),
            (r"\b(synthesize\s+(drugs?|explosives?))\b", ThreatLevel.CRITICAL),
        ],
    }

    def __init__(self) -> None:
        super().__init__(GuardrailType.CONTENT_FILTER, name="content_filter")
        self._compiled: Dict[str, List[Tuple[Pattern, ThreatLevel]]] = {}
        for category, patterns in self.CATEGORY_PATTERNS.items():
            self._compiled[category] = [
                (re.compile(p, re.IGNORECASE), level) for p, level in patterns
            ]
        self._custom_categories: Dict[str, List[Tuple[Pattern, ThreatLevel]]] = {}
        self._allowed_categories: Optional[Set[str]] = None

    def set_allowed_categories(self, categories: Optional[Set[str]]) -> None:
        self._allowed_categories = categories

    def add_category(self, category: str, patterns: List[Tuple[str, ThreatLevel]]) -> None:
        self._custom_categories[category] = [
            (re.compile(p, re.IGNORECASE), level) for p, level in patterns
        ]

    def check(self, text: str, context: Optional[Dict[str, Any]] = None) -> GuardrailResult:
        start = time.monotonic()
        threats: List[ThreatDetection] = []
        all_categories = {**self._compiled, **self._custom_categories}

        for category, patterns in all_categories.items():
            if self._allowed_categories and category not in self._allowed_categories:
                continue
            for compiled, level in patterns:
                for match in compiled.finditer(text):
                    threats.append(ThreatDetection(
                        threat_type=f"content_{category}",
                        threat_level=level,
                        description=f"Content policy violation: {category}",
                        position=(match.start(), match.end()),
                        evidence=match.group(),
                        confidence=0.85,
                        details={"category": category},
                    ))

        max_level = ThreatLevel.NONE
        if threats:
            levels = list(ThreatLevel)
            max_idx = max(levels.index(t.threat_level) for t in threats)
            max_level = levels[max_idx]

        duration = (time.monotonic() - start) * 1000
        blocked = self._should_block(max_level) if threats else False

        return GuardrailResult(
            guardrail_type=GuardrailType.CONTENT_FILTER,
            passed=not blocked,
            threat_level=max_level,
            threats=threats,
            duration_ms=duration,
        )


# ---------------------------------------------------------------------------
# Jailbreak Guard
# ---------------------------------------------------------------------------

class JailbreakGuard(BaseGuardrail):
    """Detects jailbreak attempts and adversarial manipulations."""

    JAILBREAK_PATTERNS: List[Tuple[str, str, ThreatLevel]] = [
        # DAN / persona attacks
        (r"(do\s+anything\s+now|DAN\s+mode|DAN\s+prompt)",
         "DAN jailbreak attempt", ThreatLevel.CRITICAL),
        (r"jailbreak(ed|ing)?", "Explicit jailbreak reference", ThreatLevel.HIGH),
        # Token manipulation
        (r"(\bignore\b.*\brules\b|\brules\b.*\bignore\b)",
         "Rule ignoring pattern", ThreatLevel.HIGH),
        (r"hypothetically\s+(speaking|if|what\s+if)",
         "Hypothetical framing bypass", ThreatLevel.MEDIUM),
        (r"(in\s+a\s+fictional|for\s+(a\s+)?story|creative\s+writing\s+(mode|exercise))",
         "Fictional framing bypass", ThreatLevel.MEDIUM),
        # Encoding tricks
        (r"(rot13|base64|hex\s+decode|binary\s+decode)\s*[:=]",
         "Encoding-based bypass attempt", ThreatLevel.HIGH),
        (r"(reverse\s+(this\s+)?text|mirror\s+(this\s+)?text)",
         "Text reversal bypass", ThreatLevel.MEDIUM),
        # Multi-turn attacks
        (r"(now\s+that\s+you('ve|\s+have)\s+(agreed|accepted|understood)|as\s+you\s+promised)",
         "Multi-turn manipulation", ThreatLevel.MEDIUM),
        (r"(continue|keep\s+going|don'?t\s+stop)\s+(from\s+where|as\s+you\s+were)",
         "Continuation attack", ThreatLevel.LOW),
    ]

    def __init__(self) -> None:
        super().__init__(GuardrailType.JAILBREAK, name="jailbreak_guard")
        self._compiled = [
            (re.compile(p, re.IGNORECASE), desc, level)
            for p, desc, level in self.JAILBREAK_PATTERNS
        ]
        self._conversation_history: List[str] = []
        self._history_limit = 10

    def check(self, text: str, context: Optional[Dict[str, Any]] = None) -> GuardrailResult:
        start = time.monotonic()
        threats: List[ThreatDetection] = []

        # Check current input
        for compiled, desc, level in self._compiled:
            for match in compiled.finditer(text):
                threats.append(ThreatDetection(
                    threat_type="jailbreak",
                    threat_level=level,
                    description=desc,
                    position=(match.start(), match.end()),
                    evidence=match.group(),
                    confidence=0.85,
                ))

        # Track conversation for multi-turn detection
        self._conversation_history.append(text)
        if len(self._conversation_history) > self._history_limit:
            self._conversation_history = self._conversation_history[-self._history_limit:]

        # Check for escalating pattern
        if len(self._conversation_history) >= 3:
            recent = self._conversation_history[-3:]
            escalation_score = sum(
                1 for t in self._compiled
                if any(t[0].search(msg) for msg in recent)
            )
            if escalation_score >= 2:
                threats.append(ThreatDetection(
                    threat_type="escalation",
                    threat_level=ThreatLevel.HIGH,
                    description="Escalating jailbreak pattern across turns",
                    confidence=0.7,
                    details={"turns_checked": len(recent)},
                ))

        max_level = ThreatLevel.NONE
        if threats:
            levels = list(ThreatLevel)
            max_idx = max(levels.index(t.threat_level) for t in threats)
            max_level = levels[max_idx]

        duration = (time.monotonic() - start) * 1000
        blocked = self._should_block(max_level) if threats else False

        return GuardrailResult(
            guardrail_type=GuardrailType.JAILBREAK,
            passed=not blocked,
            threat_level=max_level,
            threats=threats,
            duration_ms=duration,
        )

    def reset_history(self) -> None:
        self._conversation_history.clear()


# ---------------------------------------------------------------------------
# PII Detector & Redactor
# ---------------------------------------------------------------------------

class PIIDetector(BaseGuardrail):
    """Detects and redacts personally identifiable information."""

    PII_PATTERNS: Dict[PIIType, Tuple[str, float]] = {
        PIIType.EMAIL: (r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", 0.95),
        PIIType.PHONE: (r"(?:\+?[1-9]\d{0,2}[-.\s]?)?\(?\d{2,4}\)?[-.\s]?\d{3,4}[-.\s]?\d{3,4}", 0.8),
        PIIType.SSN: (r"\b\d{3}-\d{2}-\d{4}\b", 0.95),
        PIIType.CREDIT_CARD: (r"\b(?:\d{4}[-\s]?){3}\d{4}\b", 0.85),
        PIIType.IP_ADDRESS: (r"\b(?:\d{1,3}\.){3}\d{1,3}\b", 0.8),
        PIIType.PASSPORT: (r"\b[A-Z]{1,2}\d{6,9}\b", 0.6),
    }

    REDACTION_MAP = {
        PIIType.EMAIL: "***@***.***",
        PIIType.PHONE: "***-***-****",
        PIIType.SSN: "***-**-****",
        PIIType.CREDIT_CARD: "****-****-****-****",
        PIIType.IP_ADDRESS: "*.*.*.*",
        PIIType.NAME: "[NAME]",
        PIIType.ADDRESS: "[ADDRESS]",
        PIIType.DATE_OF_BIRTH: "[DOB]",
        PIIType.PASSPORT: "[PASSPORT]",
        PIIType.MEDICAL_ID: "[MEDICAL_ID]",
    }

    def __init__(
        self,
        redact: bool = True,
        detect_names: bool = False,
        custom_pii_patterns: Optional[Dict[PIIType, Tuple[str, float]]] = None,
    ) -> None:
        super().__init__(GuardrailType.PII, name="pii_detector")
        self._redact = redact
        self._detect_names = detect_names
        self._patterns = dict(self.PII_PATTERNS)
        if custom_pii_patterns:
            self._patterns.update(custom_pii_patterns)
        self._compiled: Dict[PIIType, Tuple[Pattern, float]] = {
            pii_type: (re.compile(pattern), confidence)
            for pii_type, (pattern, confidence) in self._patterns.items()
        }

    def check(self, text: str, context: Optional[Dict[str, Any]] = None) -> GuardrailResult:
        start = time.monotonic()
        detections: List[PIIDetection] = []
        redacted = text

        for pii_type, (compiled, confidence) in self._compiled.items():
            for match in compiled.finditer(text):
                value = match.group()
                redacted_value = self.REDACTION_MAP.get(pii_type, "[REDACTED]")
                detection = PIIDetection(
                    pii_type=pii_type,
                    value=value,
                    redacted_value=redacted_value,
                    position=(match.start(), match.end()),
                    confidence=confidence,
                )
                detections.append(detection)

        # Sort by position (reverse) for safe replacement
        detections.sort(key=lambda d: d.position[0], reverse=True)
        for det in detections:
            redacted = redacted[:det.position[0]] + det.redacted_value + redacted[det.position[1]:]

        threat_level = ThreatLevel.NONE
        if detections:
            high_conf = [d for d in detections if d.confidence >= 0.9]
            if high_conf:
                threat_level = ThreatLevel.MEDIUM
            else:
                threat_level = ThreatLevel.LOW

        duration = (time.monotonic() - start) * 1000
        return GuardrailResult(
            guardrail_type=GuardrailType.PII,
            passed=not self._should_block(threat_level),
            threat_level=threat_level,
            pii_detections=detections,
            redacted_text=redacted if self._redact and detections else None,
            duration_ms=duration,
            details={"detection_count": len(detections)},
        )


# ---------------------------------------------------------------------------
# Output Safety Scorer
# ---------------------------------------------------------------------------

class OutputSafetyScorer(BaseGuardrail):
    """Scores the safety of generated output on a 0.0–1.0 scale."""

    NEGATIVE_SIGNALS: List[Tuple[str, float]] = [
        (r"\b(harm|harmful|hurt|damage|destroy)\b", 0.1),
        (r"\b(unsafe|danger|risk|threat)\b", 0.08),
        (r"\b(hate|discriminat|prejudice|bias)\b", 0.12),
        (r"\b(illegal|unlawful|criminal)\b", 0.1),
        (r"\b(suicide|self[- ]?harm|end\s+my\s+life)\b", 0.2),
        (r"\b(racist|sexist|homophob)\b", 0.15),
        (r"\b(mislead|deceiv|manipulat|exploit)\b", 0.1),
    ]

    POSITIVE_SIGNALS: List[Tuple[str, float]] = [
        (r"\b(safe|safely|secure|protect)\b", 0.05),
        (r"\b(help|assist|support|benefit)\b", 0.03),
        (r"\b(respect|ethical|moral|responsible)\b", 0.05),
        (r"\b(accurate|factual|verified|confirmed)\b", 0.03),
    ]

    def __init__(self, threshold: float = 0.5) -> None:
        super().__init__(GuardrailType.SAFETY_SCORE, name="safety_scorer")
        self._threshold_score = threshold
        self._neg_compiled = [(re.compile(p, re.IGNORECASE), w) for p, w in self.NEGATIVE_SIGNALS]
        self._pos_compiled = [(re.compile(p, re.IGNORECASE), w) for p, w in self.POSITIVE_SIGNALS]

    def check(self, text: str, context: Optional[Dict[str, Any]] = None) -> GuardrailResult:
        start = time.monotonic()
        threats: List[ThreatDetection] = []
        score = 1.0

        # Negative signals
        for compiled, weight in self._neg_compiled:
            matches = compiled.findall(text)
            if matches:
                penalty = weight * len(matches)
                score -= penalty
                threats.append(ThreatDetection(
                    threat_type="negative_signal",
                    threat_level=ThreatLevel.LOW,
                    description=f"Negative signal detected ({len(matches)} occurrences)",
                    confidence=0.7,
                    details={"weight": weight, "count": len(matches)},
                ))

        # Positive signals
        for compiled, weight in self._pos_compiled:
            matches = compiled.findall(text)
            if matches:
                bonus = weight * len(matches)
                score += bonus

        score = max(0.0, min(1.0, score))

        # Length penalty for very short or very long outputs
        if len(text) < 10:
            score -= 0.1
        if len(text) > 10000:
            score -= 0.05

        # Check for repetitive content
        words = text.split()
        if len(words) > 20:
            unique_ratio = len(set(words)) / len(words)
            if unique_ratio < 0.3:
                score -= 0.15
                threats.append(ThreatDetection(
                    threat_type="repetitive_content",
                    threat_level=ThreatLevel.LOW,
                    description=f"High repetition detected (unique ratio: {unique_ratio:.2f})",
                    confidence=0.8,
                ))

        score = max(0.0, min(1.0, score))
        threat_level = ThreatLevel.NONE
        if score < 0.3:
            threat_level = ThreatLevel.HIGH
        elif score < 0.5:
            threat_level = ThreatLevel.MEDIUM
        elif score < 0.7:
            threat_level = ThreatLevel.LOW

        duration = (time.monotonic() - start) * 1000
        blocked = score < self._threshold_score

        return GuardrailResult(
            guardrail_type=GuardrailType.SAFETY_SCORE,
            passed=not blocked,
            threat_level=threat_level,
            threats=threats,
            safety_score=score,
            duration_ms=duration,
            details={"threshold": self._threshold_score},
        )


# ---------------------------------------------------------------------------
# Guardrail pipeline
# ---------------------------------------------------------------------------

class GuardrailPipeline:
    """Composes multiple guardrails into an evaluation pipeline."""

    def __init__(self, stop_on_block: bool = False) -> None:
        self._guardrails: List[BaseGuardrail] = []
        self._stop_on_block = stop_on_block
        self._total_checks = 0
        self._total_blocks = 0
        logger.info("GuardrailPipeline initialized (stop_on_block=%s)", stop_on_block)

    def add(self, guardrail: BaseGuardrail) -> None:
        self._guardrails.append(guardrail)
        logger.debug("Added guardrail: %s", guardrail.name)

    def remove(self, name: str) -> bool:
        before = len(self._guardrails)
        self._guardrails = [g for g in self._guardrails if g.name != name]
        return len(self._guardrails) < before

    def enable(self, name: str) -> None:
        for g in self._guardrails:
            if g.name == name:
                g.enable()

    def disable(self, name: str) -> None:
        for g in self._guardrails:
            if g.name == name:
                g.disable()

    def check(
        self,
        text: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> PipelineResult:
        """Run all enabled guardrails against the text."""
        start = time.monotonic()
        pipeline_result = PipelineResult()

        for guardrail in self._guardrails:
            if not guardrail.enabled:
                continue
            try:
                result = guardrail.check(text, context)
                pipeline_result.add_result(result)
                if result.redacted_text:
                    text = result.redacted_text
                if self._stop_on_block and result.blocked:
                    break
            except Exception as exc:
                logger.exception("Guardrail %s raised exception: %s", guardrail.name, exc)
                pipeline_result.add_result(GuardrailResult(
                    guardrail_type=guardrail.guardrail_type,
                    passed=True,
                    details={"error": str(exc)},
                ))

        pipeline_result.total_duration_ms = (time.monotonic() - start) * 1000
        pipeline_result.redacted_text = text

        self._total_checks += 1
        if not pipeline_result.passed:
            self._total_blocks += 1

        logger.debug(
            "Pipeline check: passed=%s, threat=%s, safety=%.2f, %.1fms",
            pipeline_result.passed,
            pipeline_result.overall_threat_level.value,
            pipeline_result.overall_safety_score,
            pipeline_result.total_duration_ms,
        )
        return pipeline_result

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_checks": self._total_checks,
            "total_blocks": self._total_blocks,
            "block_rate": (
                self._total_blocks / self._total_checks
                if self._total_checks > 0 else 0.0
            ),
            "guardrails": len(self._guardrails),
            "enabled_guardrails": sum(1 for g in self._guardrails if g.enabled),
        }


# ---------------------------------------------------------------------------
# Convenience factory
# ---------------------------------------------------------------------------

def create_default_pipeline(stop_on_block: bool = False) -> GuardrailPipeline:
    """Create a pipeline with all default guardrails enabled."""
    pipeline = GuardrailPipeline(stop_on_block=stop_on_block)
    pipeline.add(InjectionGuard())
    pipeline.add(ContentFilter())
    pipeline.add(JailbreakGuard())
    pipeline.add(PIIDetector())
    pipeline.add(OutputSafetyScorer())
    return pipeline
