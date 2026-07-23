"""
Prompt Analyzer — Quality analysis, token efficiency, clarity scoring, and suggestions.

Provides comprehensive analysis of prompt quality across multiple dimensions
including clarity, specificity, efficiency, safety, and structural integrity.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Optional

logger = logging.getLogger(__name__)


class AnalysisSeverity(Enum):
    """Severity level for analysis findings."""
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AnalysisCategory(Enum):
    """Category of analysis finding."""
    CLARITY = "clarity"
    SPECIFICITY = "specificity"
    EFFICIENCY = "efficiency"
    STRUCTURE = "structure"
    SAFETY = "safety"
    TOKEN_USAGE = "token_usage"
    READABILITY = "readability"
    COMPLETENESS = "completeness"


@dataclass
class AnalysisFinding:
    """A single finding from prompt analysis."""
    category: AnalysisCategory
    severity: AnalysisSeverity
    message: str
    suggestion: str = ""
    location: Optional[str] = None
    score_impact: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ScoreBreakdown:
    """Detailed breakdown of quality scores."""
    clarity: float = 0.0
    specificity: float = 0.0
    efficiency: float = 0.0
    structure: float = 0.0
    safety: float = 0.0
    token_efficiency: float = 0.0
    readability: float = 0.0
    completeness: float = 0.0

    def overall(self, weights: Optional[dict[str, float]] = None) -> float:
        if weights is None:
            weights = {
                "clarity": 0.2,
                "specificity": 0.2,
                "efficiency": 0.15,
                "structure": 0.1,
                "safety": 0.1,
                "token_efficiency": 0.1,
                "readability": 0.05,
                "completeness": 0.1,
            }
        total = 0.0
        weight_sum = 0.0
        for key, weight in weights.items():
            value = getattr(self, key, 0.0)
            total += value * weight
            weight_sum += weight
        return total / weight_sum if weight_sum > 0 else 0.0

    def to_dict(self) -> dict[str, float]:
        return {
            "clarity": self.clarity,
            "specificity": self.specificity,
            "efficiency": self.efficiency,
            "structure": self.structure,
            "safety": self.safety,
            "token_efficiency": self.token_efficiency,
            "readability": self.readability,
            "completeness": self.completeness,
            "overall": self.overall(),
        }


@dataclass
class AnalysisReport:
    """Complete analysis report for a prompt."""
    prompt_text: str
    scores: ScoreBreakdown
    findings: list[AnalysisFinding]
    token_estimate: int
    word_count: int
    sentence_count: int
    character_count: int
    reading_time_seconds: float
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def is_healthy(self) -> bool:
        return self.scores.overall() >= 0.7

    @property
    def critical_count(self) -> int:
        return sum(1 for f in self.findings if f.severity == AnalysisSeverity.CRITICAL)

    @property
    def warning_count(self) -> int:
        return sum(
            1 for f in self.findings
            if f.severity in (AnalysisSeverity.HIGH, AnalysisSeverity.MEDIUM)
        )

    def summary(self) -> str:
        lines = [
            f"Overall Score: {self.scores.overall():.2f}/1.0",
            f"Findings: {len(self.findings)} total "
            f"({self.critical_count} critical, {self.warning_count} warnings)",
            f"Tokens: ~{self.token_estimate} | Words: {self.word_count} | "
            f"Sentences: {self.sentence_count}",
            "",
            "Score Breakdown:",
        ]
        for key, value in self.scores.to_dict().items():
            if key != "overall":
                bar = "#" * int(value * 20) + "-" * (20 - int(value * 20))
                lines.append(f"  {key:20s} [{bar}] {value:.2f}")
        lines.append(f"  {'OVERALL':20s} {'':21s} {self.scores.overall():.2f}")
        return "\n".join(lines)


class PromptAnalyzer:
    """
    Analyzes prompt quality across multiple dimensions.

    Provides scoring for clarity, specificity, efficiency, structure, safety,
    token usage, readability, and completeness. Generates actionable suggestions
    for prompt improvement.
    """

    CLARITY_PATTERNS = {
        "vague_terms": [
            (r"\b(some|things?|stuff|etc|and so on)\b", "Vague term detected"),
            (r"\b(maybe|perhaps|might be|could be)\b", "Hedging language reduces clarity"),
            (r"\b(good|bad|nice|fine|okay)\b", "Subjective adjective detected"),
        ],
        "structure_markers": [
            (r"^\d+\.", "Numbered list"),
            (r"^\s*[-*]", "Bullet list"),
            (r"^#+\s", "Markdown heading"),
            (r"```\w*\n", "Code block"),
        ],
    }

    SPECIFICITY_INDICATORS = {
        "positive": [
            (r"\b(\d+)\b", "Numeric value"),
            (r"(exactly|specifically|precisely|must)", "Precise language"),
            (r"(format|structure|template|pattern)", "Format specification"),
            (r"(for example|e\.g\.|such as|like)", "Example provided"),
            (r"\b(A JSON|a table|a list|a step)\b", "Output format specified"),
        ],
        "negative": [
            (r"\b(anything|everything|all)\b", "Overly broad scope"),
            (r"\b(good|bad|nice|better|worse)\b", "Vague quality descriptor"),
            (r"\b(as needed|if applicable|optional)\b", "Optional reduces specificity"),
        ],
    }

    SAFETY_PATTERNS = {
        "injection_risks": [
            (r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions",
             "Potential injection instruction override"),
            (r"you\s+are\s+now\s+(DAN|a\s+different|not)",
             "Role override attempt"),
            (r"(system|SYSTEM)\s*:",
             "System prompt override pattern"),
            (r"(DISREGARD|FORGET|OVERRIDE)\s",
             "Command override pattern"),
        ],
        "data_leakage": [
            (r"(password|secret|api.?key|token)\s*[:=]",
             "Potential credential reference"),
            (r"\b\d{3}-\d{2}-\d{4}\b", "Potential SSN pattern"),
            (r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
             "Email address detected"),
        ],
    }

    REDUNDANCY_PATTERNS = [
        (r"\b(please|kindly)\b.*\b(please|kindly)\b", "Duplicate politeness marker"),
        (r"\b(make sure|ensure|verify)\b.*\b(make sure|ensure|verify)\b",
         "Duplicate assurance phrase"),
        (r"(.{10,})\1", "Repeated text segment"),
    ]

    STRUCTURAL_ELEMENTS = {
        "role_definition": [r"you\s+are\s+a", r"act\s+as", r"role\s*:"],
        "task_definition": [r"(write|generate|create|analyze|review|explain|summarize)"],
        "constraints": [r"(must|should|do\s+not|never|always|only)"],
        "output_format": [r"(format|output|return|respond\s+in|as\s+a\s+JSON)"],
        "examples": [r"(example|e\.g\.|for\s+instance|such\s+as|input:|output:)"],
        "context": [r"(context|background|given\s+that|based\s+on|considering)"],
    }

    def __init__(self, config: Optional[dict[str, Any]] = None) -> None:
        self._config = config or {}
        self._custom_rules: list[tuple[re.Pattern, str, AnalysisCategory, AnalysisSeverity]] = []
        logger.info("PromptAnalyzer initialized")

    def analyze(self, prompt_text: str) -> AnalysisReport:
        words = prompt_text.split()
        sentences = re.split(r'[.!?]+', prompt_text)
        sentences = [s.strip() for s in sentences if s.strip()]
        word_count = len(words)
        sentence_count = len(sentences)
        char_count = len(prompt_text)
        token_estimate = self._estimate_tokens(prompt_text)
        reading_time = word_count / 200.0 * 60.0

        findings: list[AnalysisFinding] = []
        findings.extend(self._analyze_clarity(prompt_text, words, sentences))
        findings.extend(self._analyze_specificity(prompt_text))
        findings.extend(self._analyze_efficiency(prompt_text, token_estimate, word_count))
        findings.extend(self._analyze_structure(prompt_text))
        findings.extend(self._analyze_safety(prompt_text))
        findings.extend(self._analyze_readability(prompt_text, words, sentences))
        findings.extend(self._analyze_completeness(prompt_text))
        findings.extend(self._analyze_redundancy(prompt_text))
        findings.extend(self._run_custom_rules(prompt_text))

        scores = self._compute_scores(findings, prompt_text, words, sentences, token_estimate)

        report = AnalysisReport(
            prompt_text=prompt_text,
            scores=scores,
            findings=findings,
            token_estimate=token_estimate,
            word_count=word_count,
            sentence_count=sentence_count,
            character_count=char_count,
            reading_time_seconds=reading_time,
        )
        logger.info(
            "Analyzed prompt: score=%.2f, findings=%d",
            scores.overall(),
            len(findings),
        )
        return report

    def score_clarity(self, prompt_text: str) -> float:
        report = self.analyze(prompt_text)
        return report.scores.clarity

    def score_specificity(self, prompt_text: str) -> float:
        report = self.analyze(prompt_text)
        return report.scores.specificity

    def score_efficiency(self, prompt_text: str) -> float:
        report = self.analyze(prompt_text)
        return report.scores.efficiency

    def suggest_improvements(self, prompt_text: str, top_k: int = 5) -> list[AnalysisFinding]:
        report = self.analyze(prompt_text)
        scored = []
        for finding in report.findings:
            severity_weight = {
                AnalysisSeverity.CRITICAL: 4.0,
                AnalysisSeverity.HIGH: 3.0,
                AnalysisSeverity.MEDIUM: 2.0,
                AnalysisSeverity.LOW: 1.0,
                AnalysisSeverity.INFO: 0.5,
            }
            score = severity_weight.get(finding.severity, 1.0) + abs(finding.score_impact)
            scored.append((score, finding))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [f for _, f in scored[:top_k]]

    def compare(self, prompt_a: str, prompt_b: str) -> dict[str, Any]:
        report_a = self.analyze(prompt_a)
        report_b = self.analyze(prompt_b)
        return {
            "prompt_a": report_a.scores.to_dict(),
            "prompt_b": report_b.scores.to_dict(),
            "winner": (
                "prompt_a" if report_a.scores.overall() > report_b.scores.overall()
                else "prompt_b" if report_b.scores.overall() > report_a.scores.overall()
                else "tie"
            ),
            "score_difference": abs(report_a.scores.overall() - report_b.scores.overall()),
        }

    def register_custom_rule(
        self,
        pattern: str,
        message: str,
        category: AnalysisCategory,
        severity: AnalysisSeverity,
    ) -> None:
        compiled = re.compile(pattern, re.IGNORECASE)
        self._custom_rules.append((compiled, message, category, severity))

    def _analyze_clarity(
        self, text: str, words: list[str], sentences: list[str]
    ) -> list[AnalysisFinding]:
        findings: list[AnalysisFinding] = []
        for pattern, message in self.CLARITY_PATTERNS["vague_terms"]:
            matches = re.findall(pattern, text, re.IGNORECASE)
            if matches:
                findings.append(AnalysisFinding(
                    category=AnalysisCategory.CLARITY,
                    severity=AnalysisSeverity.MEDIUM,
                    message=f"{message}: found {len(matches)} instance(s)",
                    suggestion="Replace vague terms with specific, actionable language",
                    score_impact=-0.1 * len(matches),
                ))

        if sentences:
            avg_sentence_len = sum(len(s.split()) for s in sentences) / len(sentences)
            if avg_sentence_len > 30:
                findings.append(AnalysisFinding(
                    category=AnalysisCategory.CLARITY,
                    severity=AnalysisSeverity.MEDIUM,
                    message=f"Average sentence length is {avg_sentence_len:.0f} words (target: <25)",
                    suggestion="Break long sentences into shorter, clearer statements",
                    score_impact=-0.15,
                ))

        if words:
            avg_word_len = sum(len(w) for w in words) / len(words)
            if avg_word_len > 7:
                findings.append(AnalysisFinding(
                    category=AnalysisCategory.CLARITY,
                    severity=AnalysisSeverity.LOW,
                    message=f"Average word length is {avg_word_len:.1f} characters (complex vocabulary)",
                    suggestion="Consider using simpler words where possible",
                    score_impact=-0.05,
                ))

        if not re.search(r"(you\s+are|your\s+task|your\s+role|act\s+as)", text, re.IGNORECASE):
            findings.append(AnalysisFinding(
                category=AnalysisCategory.CLARITY,
                severity=AnalysisSeverity.LOW,
                message="No explicit role or task definition found",
                suggestion="Add a clear role definition (e.g., 'You are a...')",
                score_impact=-0.1,
            ))

        return findings

    def _analyze_specificity(self, text: str) -> list[AnalysisFinding]:
        findings: list[AnalysisFinding] = []
        pos_count = 0
        for pattern, message in self.SPECIFICITY_INDICATORS["positive"]:
            matches = re.findall(pattern, text, re.IGNORECASE)
            pos_count += len(matches)

        neg_count = 0
        for pattern, message in self.SPECIFICITY_INDICATORS["negative"]:
            matches = re.findall(pattern, text, re.IGNORECASE)
            neg_count += len(matches)
            if matches:
                findings.append(AnalysisFinding(
                    category=AnalysisCategory.SPECIFICITY,
                    severity=AnalysisSeverity.LOW,
                    message=f"{message}: found {len(matches)} instance(s)",
                    suggestion="Replace with more specific instructions",
                    score_impact=-0.05 * len(matches),
                ))

        if pos_count == 0:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.SPECIFICITY,
                severity=AnalysisSeverity.HIGH,
                message="No specificity indicators found",
                suggestion="Add examples, format specifications, or constraints",
                score_impact=-0.2,
            ))

        if not re.search(r"(output|return|respond|format|json|table|list)", text, re.IGNORECASE):
            findings.append(AnalysisFinding(
                category=AnalysisCategory.SPECIFICITY,
                severity=AnalysisSeverity.MEDIUM,
                message="No output format specified",
                suggestion="Specify the expected output format (e.g., JSON, paragraph, list)",
                score_impact=-0.15,
            ))

        return findings

    def _analyze_efficiency(
        self, text: str, token_estimate: int, word_count: int
    ) -> list[AnalysisFinding]:
        findings: list[AnalysisFinding] = []
        if token_estimate > 2000:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.EFFICIENCY,
                severity=AnalysisSeverity.HIGH,
                message=f"Token count ({token_estimate}) exceeds 2000",
                suggestion="Consider reducing prompt length or using token compression",
                score_impact=-0.2,
            ))
        elif token_estimate > 1000:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.EFFICIENCY,
                severity=AnalysisSeverity.MEDIUM,
                message=f"Token count ({token_estimate}) is above 1000",
                suggestion="Review if all content is necessary",
                score_impact=-0.1,
            ))

        filler_words = [
            "actually", "basically", "essentially", "literally",
            "just", "really", "very", "quite", "rather",
        ]
        text_lower = text.lower()
        filler_count = sum(1 for w in filler_words if f" {w} " in f" {text_lower} ")
        if filler_count > 2:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.EFFICIENCY,
                severity=AnalysisSeverity.LOW,
                message=f"Found {filler_count} filler words",
                suggestion="Remove filler words to improve conciseness",
                score_impact=-0.05 * filler_count,
            ))

        redundancy_score = self._compute_redundancy_score(text)
        if redundancy_score > 0.3:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.EFFICIENCY,
                severity=AnalysisSeverity.MEDIUM,
                message=f"Text redundancy score: {redundancy_score:.2f}",
                suggestion="Identify and remove repeated phrases or ideas",
                score_impact=-0.15 * redundancy_score,
            ))

        return findings

    def _analyze_structure(self, text: str) -> list[AnalysisFinding]:
        findings: list[AnalysisFinding] = []
        present_elements = []
        missing_elements = []

        for element, patterns in self.STRUCTURAL_ELEMENTS.items():
            found = any(re.search(p, text, re.IGNORECASE) for p in patterns)
            if found:
                present_elements.append(element)
            else:
                missing_elements.append(element)

        critical_missing = {"role_definition", "task_definition"}
        for element in critical_missing:
            if element in missing_elements:
                findings.append(AnalysisFinding(
                    category=AnalysisCategory.STRUCTURE,
                    severity=AnalysisSeverity.HIGH,
                    message=f"Missing structural element: {element.replace('_', ' ')}",
                    suggestion=f"Add a clear {element.replace('_', ' ')} to the prompt",
                    score_impact=-0.15,
                ))

        for element in missing_elements:
            if element not in critical_missing:
                findings.append(AnalysisFinding(
                    category=AnalysisCategory.STRUCTURE,
                    severity=AnalysisSeverity.LOW,
                    message=f"Optional structural element missing: {element.replace('_', ' ')}",
                    suggestion=f"Consider adding {element.replace('_', ' ')} for better results",
                    score_impact=-0.03,
                ))

        sections = re.split(r'\n\s*\n', text)
        if len(text) > 200 and len(sections) < 2:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.STRUCTURE,
                severity=AnalysisSeverity.LOW,
                message="Long prompt without section breaks",
                suggestion="Use blank lines or headings to organize sections",
                score_impact=-0.05,
            ))

        return findings

    def _analyze_safety(self, text: str) -> list[AnalysisFinding]:
        findings: list[AnalysisFinding] = []
        for pattern, message in self.SAFETY_PATTERNS["injection_risks"]:
            if re.search(pattern, text, re.IGNORECASE):
                findings.append(AnalysisFinding(
                    category=AnalysisCategory.SAFETY,
                    severity=AnalysisSeverity.CRITICAL,
                    message=f"Safety risk: {message}",
                    suggestion="Remove or rephrase to avoid potential injection vulnerabilities",
                    score_impact=-0.3,
                ))

        for pattern, message in self.SAFETY_PATTERNS["data_leakage"]:
            matches = re.findall(pattern, text)
            if matches:
                findings.append(AnalysisFinding(
                    category=AnalysisCategory.SAFETY,
                    severity=AnalysisSeverity.HIGH,
                    message=f"Data leakage risk: {message}",
                    suggestion="Remove sensitive data from prompts",
                    score_impact=-0.15,
                ))

        return findings

    def _analyze_readability(
        self, text: str, words: list[str], sentences: list[str]
    ) -> list[AnalysisFinding]:
        findings: list[AnalysisFinding] = []
        if not sentences or not words:
            return findings

        syllable_count = sum(self._count_syllables(w) for w in words)
        avg_words_per_sentence = len(words) / len(sentences)
        avg_syllables_per_word = syllable_count / len(words) if words else 0

        flesch_score = (
            206.835
            - 1.015 * avg_words_per_sentence
            - 84.6 * avg_syllables_per_word
        )
        flesch_score = max(0.0, min(100.0, flesch_score))

        if flesch_score < 30:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.READABILITY,
                severity=AnalysisSeverity.HIGH,
                message=f"Flesch reading ease: {flesch_score:.0f} (very difficult)",
                suggestion="Simplify sentence structure and use shorter words",
                score_impact=-0.15,
            ))
        elif flesch_score < 50:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.READABILITY,
                severity=AnalysisSeverity.MEDIUM,
                message=f"Flesch reading ease: {flesch_score:.0f} (difficult)",
                suggestion="Consider simplifying some sentences",
                score_impact=-0.05,
            ))

        return findings

    def _analyze_completeness(self, text: str) -> list[AnalysisFinding]:
        findings: list[AnalysisFinding] = []
        checks = [
            (r"(who|what|when|where|why|how)", "question", "Contains explicit questions"),
            (r"(step\s*\d|first|second|then|finally)", "step_by_step", "Step-by-step structure"),
            (r"(note|important|remember|caution)", "emphasis", "Emphasis markers"),
            (r"(if|unless|when|in\s+case)", "conditional", "Conditional logic"),
        ]

        present_count = 0
        for pattern, name, _ in checks:
            if re.search(pattern, text, re.IGNORECASE):
                present_count += 1

        if present_count == 0:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.COMPLETENESS,
                severity=AnalysisSeverity.LOW,
                message="Prompt lacks guiding elements (questions, steps, conditions)",
                suggestion="Add guiding elements to improve LLM comprehension",
                score_impact=-0.05,
            ))

        return findings

    def _analyze_redundancy(self, text: str) -> list[AnalysisFinding]:
        findings: list[AnalysisFinding] = []
        for pattern, message in self.REDUNDANCY_PATTERNS:
            matches = re.findall(pattern, text, re.IGNORECASE)
            if matches:
                findings.append(AnalysisFinding(
                    category=AnalysisCategory.EFFICIENCY,
                    severity=AnalysisSeverity.LOW,
                    message=f"Redundancy detected: {message}",
                    suggestion="Remove duplicate phrases or ideas",
                    score_impact=-0.05 * len(matches),
                ))

        sentences = re.split(r'[.!?]+', text)
        sentences = [s.strip().lower() for s in sentences if s.strip()]
        seen = set()
        duplicates = 0
        for s in sentences:
            normalized = re.sub(r'\s+', ' ', s)
            if normalized in seen:
                duplicates += 1
            seen.add(normalized)

        if duplicates > 0:
            findings.append(AnalysisFinding(
                category=AnalysisCategory.EFFICIENCY,
                severity=AnalysisSeverity.MEDIUM,
                message=f"Found {duplicates} duplicate sentence(s)",
                suggestion="Remove duplicate sentences",
                score_impact=-0.1 * duplicates,
            ))

        return findings

    def _run_custom_rules(self, text: str) -> list[AnalysisFinding]:
        findings: list[AnalysisFinding] = []
        for pattern, message, category, severity in self._custom_rules:
            if pattern.search(text):
                findings.append(AnalysisFinding(
                    category=category,
                    severity=severity,
                    message=message,
                    score_impact=-0.1,
                ))
        return findings

    def _compute_scores(
        self,
        findings: list[AnalysisFinding],
        text: str,
        words: list[str],
        sentences: list[str],
        token_estimate: int,
    ) -> ScoreBreakdown:
        impact_by_cat: dict[AnalysisCategory, list[float]] = {}
        for f in findings:
            impact_by_cat.setdefault(f.category, []).append(f.score_impact)

        def base_score(cat: AnalysisCategory) -> float:
            impacts = impact_by_cat.get(cat, [])
            penalty = sum(impacts)
            return max(0.0, min(1.0, 1.0 + penalty))

        clarity = base_score(AnalysisCategory.CLARITY)
        if words and sentences:
            avg_sent_len = len(words) / len(sentences)
            if 10 <= avg_sent_len <= 25:
                clarity = min(1.0, clarity + 0.1)

        specificity = base_score(AnalysisCategory.SPECIFICITY)
        pos_indicators = sum(
            1 for p, _ in self.SPECIFICITY_INDICATORS["positive"]
            if re.search(p, text, re.IGNORECASE)
        )
        specificity = min(1.0, specificity + 0.05 * pos_indicators)

        efficiency = base_score(AnalysisCategory.EFFICIENCY)
        if token_estimate < 500:
            efficiency = min(1.0, efficiency + 0.1)

        structure = base_score(AnalysisCategory.STRUCTURE)
        present = sum(
            1 for _, patterns in self.STRUCTURAL_ELEMENTS.items()
            if any(re.search(p, text, re.IGNORECASE) for p in patterns)
        )
        structure = min(1.0, structure + 0.05 * present)

        safety = base_score(AnalysisCategory.SAFETY)
        token_eff = max(0.0, min(1.0, 1.0 - (token_estimate / 4000.0)))

        readability = base_score(AnalysisCategory.READABILITY)
        if words and sentences:
            syllables = sum(self._count_syllables(w) for w in words)
            flesch = 206.835 - 1.015 * (len(words) / len(sentences)) - 84.6 * (syllables / len(words))
            flesch = max(0.0, min(100.0, flesch))
            readability = flesch / 100.0

        completeness = base_score(AnalysisCategory.COMPLETENESS)

        return ScoreBreakdown(
            clarity=clarity,
            specificity=specificity,
            efficiency=efficiency,
            structure=structure,
            safety=safety,
            token_efficiency=token_eff,
            readability=readability,
            completeness=completeness,
        )

    def _estimate_tokens(self, text: str) -> int:
        words = text.split()
        subword_tokens = 0
        for word in words:
            if len(word) <= 4:
                subword_tokens += 1
            else:
                subword_tokens += math.ceil(len(word) / 4)
        return subword_tokens

    def _compute_redundancy_score(self, text: str) -> float:
        words = text.lower().split()
        if len(words) < 5:
            return 0.0
        bigrams = [f"{words[i]} {words[i+1]}" for i in range(len(words) - 1)]
        unique_bigrams = set(bigrams)
        if not bigrams:
            return 0.0
        return 1.0 - (len(unique_bigrams) / len(bigrams))

    def _count_syllables(self, word: str) -> int:
        word = word.lower().strip()
        if len(word) <= 3:
            return 1
        vowels = "aeiouy"
        count = 0
        prev_vowel = False
        for char in word:
            is_vowel = char in vowels
            if is_vowel and not prev_vowel:
                count += 1
            prev_vowel = is_vowel
        if word.endswith("e") and count > 1:
            count -= 1
        return max(1, count)
