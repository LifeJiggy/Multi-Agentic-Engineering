"""
Document Summarizer for Multi-Agent Engineering System.

Provides extractive and abstractive summarization methods with key point
extraction for documents of varying lengths and types.
"""

from __future__ import annotations

import logging
import math
import re
import time
from collections import defaultdict, Counter
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)


class SummaryMethod(Enum):
    """Available document summarization methods."""
    EXTRACTIVE = auto()
    ABSTRACTIVE = auto()
    HYBRID = auto()
    TFIDF_BASED = auto()
    LEAD_N = auto()
    SENTENCE_RANK = auto()


@dataclass
class KeyPoint:
    """A extracted key point from a document."""
    text: str
    score: float
    source_sentence: str = ""
    position: int = 0
    category: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class DocumentSummaryConfig:
    """Configuration for document summarization."""
    method: SummaryMethod = SummaryMethod.EXTRACTIVE
    max_summary_length: int = 500
    max_key_points: int = 10
    sentence_count: int = 5
    summary_ratio: float = 0.3
    min_sentence_length: int = 10
    max_sentence_length: int = 300
    preserve_structure: bool = True
    include_key_points: bool = True
    include_metadata: bool = False
    deduplicate_sentences: bool = True
    dedup_threshold: float = 0.8
    weighting_method: str = "tfidf"
    temperature: float = 1.0
    language: str = "en"
    split_paragraphs: bool = True


@dataclass
class DocumentSummaryResult:
    """Result of document summarization."""
    summary: str
    key_points: List[KeyPoint]
    method_used: SummaryMethod
    original_length: int
    summary_length: int
    compression_ratio: float
    sentence_count: int
    duration_ms: float = 0.0
    sections: Dict[str, str] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def key_point_texts(self) -> List[str]:
        return [kp.text for kp in self.key_points]


class SentenceProcessor:
    """Processes and analyzes individual sentences."""

    _ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "inc", "ltd", "etc", "vs"}
    _SENTENCE_END = re.compile(r'(?<=[.!?])\s+(?=[A-Z"])')

    @classmethod
    def split_sentences(cls, text: str) -> List[str]:
        parts = cls._SENTENCE_END.split(text)
        sentences: List[str] = []
        for part in parts:
            part = part.strip()
            if part:
                words = part.split()
                is_abbrev = any(w.rstrip(".").lower() in cls._ABBREVIATIONS for w in words[-2:])
                if is_abbrev and len(parts) > 1:
                    continue
                sentences.append(part)
        return sentences

    @classmethod
    def sentence_length(cls, sentence: str) -> int:
        return len(sentence.split())

    @classmethod
    def word_frequencies(cls, text: str) -> Dict[str, float]:
        stop_words = {
            "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
            "have", "has", "had", "do", "does", "did", "will", "would", "could",
            "should", "may", "might", "can", "shall", "to", "of", "in", "for",
            "on", "with", "at", "by", "from", "as", "into", "this", "that",
            "it", "its", "and", "but", "or", "not", "so", "if", "then",
        }
        words = re.findall(r'\b[a-zA-Z]{3,}\b', text.lower())
        total = len(words)
        if total == 0:
            return {}
        freq = Counter(w for w in words if w not in stop_words)
        return {word: count / total for word, count in freq.items()}

    @classmethod
    def tfidf_score(
        cls,
        sentence: str,
        doc_freqs: Dict[str, float],
        total_docs: int = 1,
    ) -> float:
        words = re.findall(r'\b[a-zA-Z]{3,}\b', sentence.lower())
        if not words:
            return 0.0
        tf = Counter(words)
        score = 0.0
        for word, count in tf.items():
            term_tf = count / len(words)
            idf = doc_freqs.get(word, 0.1)
            score += term_tf * idf
        return score / max(len(words), 1)

    @classmethod
    def position_score(cls, index: int, total: int) -> float:
        if total <= 1:
            return 1.0
        normalized = index / (total - 1)
        if normalized < 0.1:
            return 1.0
        if normalized < 0.3:
            return 0.8
        if normalized > 0.9:
            return 0.9
        return 0.5

    @classmethod
    def similarity(cls, a: str, b: str) -> float:
        words_a = set(a.lower().split())
        words_b = set(b.lower().split())
        if not words_a or not words_b:
            return 0.0
        intersection = words_a & words_b
        union = words_a | words_b
        return len(intersection) / len(union) if union else 0.0


class ExtractiveSummarizer:
    """Extractive summarization by selecting the most important sentences."""

    def __init__(self, config: DocumentSummaryConfig | None = None) -> None:
        self._config = config or DocumentSummaryConfig()
        self._processor = SentenceProcessor()

    def summarize(self, text: str) -> Tuple[str, List[KeyPoint]]:
        sentences = self._processor.split_sentences(text)
        if not sentences:
            return text, []

        doc_freqs = self._processor.word_frequencies(text)
        total = len(sentences)

        scored: List[Tuple[float, int, str]] = []
        for i, sentence in enumerate(sentences):
            length = self._processor.sentence_length(sentence)
            if length < self._config.min_sentence_length:
                continue
            if length > self._config.max_sentence_length:
                continue

            tfidf = self._processor.tfidf_score(sentence, doc_freqs, total)
            position = self._processor.position_score(i, total)
            length_score = 1.0 - abs(length - 20) / 40
            length_score = max(0.1, min(1.0, length_score))

            combined = 0.5 * tfidf + 0.25 * position + 0.25 * length_score
            scored.append((combined, i, sentence))

        scored.sort(key=lambda x: x[0], reverse=True)

        n_sentences = min(
            self._config.sentence_count,
            max(1, int(total * self._config.summary_ratio)),
        )

        selected = scored[:n_sentences]
        selected.sort(key=lambda x: x[1])

        summary_parts: List[str] = []
        key_points: List[KeyPoint] = []
        for rank, (score, idx, sentence) in enumerate(selected):
            summary_parts.append(sentence)
            key_points.append(KeyPoint(
                text=sentence,
                score=score,
                source_sentence=sentence,
                position=idx,
                category="extractive",
            ))

        summary = " ".join(summary_parts)
        return summary, key_points


class TFIDFSummarizer:
    """TF-IDF weighted sentence extraction."""

    def __init__(self, config: DocumentSummaryConfig | None = None) -> None:
        self._config = config or DocumentSummaryConfig()
        self._processor = SentenceProcessor()

    def summarize(self, text: str) -> Tuple[str, List[KeyPoint]]:
        sentences = self._processor.split_sentences(text)
        if not sentences:
            return text, []

        doc_freqs: Dict[str, float] = defaultdict(float)
        for sentence in sentences:
            words = set(re.findall(r'\b[a-zA-Z]{3,}\b', sentence.lower()))
            for word in words:
                doc_freqs[word] += 1.0

        total_docs = len(sentences)
        idf_scores = {
            word: math.log((total_docs + 1) / (count + 1)) + 1
            for word, count in doc_freqs.items()
        }

        scored: List[Tuple[float, int, str]] = []
        for i, sentence in enumerate(sentences):
            words = re.findall(r'\b[a-zA-Z]{3,}\b', sentence.lower())
            if not words:
                continue
            tf = Counter(words)
            score = sum(
                (count / len(words)) * idf_scores.get(word, 1.0)
                for word, count in tf.items()
            )
            position_bonus = self._processor.position_score(i, len(sentences))
            final_score = score * (0.7 + 0.3 * position_bonus)
            scored.append((final_score, i, sentence))

        scored.sort(key=lambda x: x[0], reverse=True)

        n = min(self._config.sentence_count, len(scored))
        selected = scored[:n]
        selected.sort(key=lambda x: x[1])

        summary_parts: List[str] = []
        key_points: List[KeyPoint] = []
        for rank, (score, idx, sentence) in enumerate(selected):
            summary_parts.append(sentence)
            key_points.append(KeyPoint(
                text=sentence, score=score, position=idx, category="tfidf"
            ))

        return " ".join(summary_parts), key_points


class LeadNSummarizer:
    """Extracts the first N sentences as summary."""

    def __init__(self, config: DocumentSummaryConfig | None = None) -> None:
        self._config = config or DocumentSummaryConfig()
        self._processor = SentenceProcessor()

    def summarize(self, text: str) -> Tuple[str, List[KeyPoint]]:
        sentences = self._processor.split_sentences(text)
        n = min(self._config.sentence_count, len(sentences))
        selected = sentences[:n]
        key_points = [
            KeyPoint(text=s, score=1.0 - i * 0.1, position=i, category="lead")
            for i, s in enumerate(selected)
        ]
        return " ".join(selected), key_points


class SentenceRankSummarizer:
    """TextRank-inspired sentence ranking."""

    def __init__(self, config: DocumentSummaryConfig | None = None) -> None:
        self._config = config or DocumentSummaryConfig()
        self._processor = SentenceProcessor()

    def _build_similarity_graph(
        self, sentences: List[str]
    ) -> List[List[float]]:
        n = len(sentences)
        graph = [[0.0] * n for _ in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                sim = self._processor.similarity(sentences[i], sentences[j])
                graph[i][j] = sim
                graph[j][i] = sim
        return graph

    def _pagerank(
        self,
        graph: List[List[float]],
        iterations: int = 30,
        damping: float = 0.85,
    ) -> List[float]:
        n = len(graph)
        if n == 0:
            return []
        scores = [1.0 / n] * n

        for _ in range(iterations):
            new_scores = [0.0] * n
            for i in range(n):
                rank_sum = 0.0
                for j in range(n):
                    if i != j and sum(graph[j]) > 0:
                        rank_sum += graph[j][i] / sum(graph[j])
                new_scores[i] = (1 - damping) / n + damping * rank_sum
            scores = new_scores

        return scores

    def summarize(self, text: str) -> Tuple[str, List[KeyPoint]]:
        sentences = self._processor.split_sentences(text)
        if not sentences:
            return text, []

        graph = self._build_similarity_graph(sentences)
        scores = self._pagerank(graph)

        scored = [(scores[i], i, s) for i, s in enumerate(sentences)]
        scored.sort(key=lambda x: x[0], reverse=True)

        n = min(self._config.sentence_count, len(scored))
        selected = scored[:n]
        selected.sort(key=lambda x: x[1])

        summary_parts: List[str] = []
        key_points: List[KeyPoint] = []
        for rank, (score, idx, sentence) in enumerate(selected):
            summary_parts.append(sentence)
            key_points.append(KeyPoint(
                text=sentence, score=score, position=idx, category="pagerank"
            ))

        return " ".join(summary_parts), key_points


class KeyPointExtractor:
    """Extracts key points from document text."""

    def __init__(self) -> None:
        self._processor = SentenceProcessor()
        self._key_patterns = [
            re.compile(r'\b(important|critical|key|main|primary|essential)\b', re.I),
            re.compile(r'\b(conclusion|summary|result|finding|recommendation)\b', re.I),
            re.compile(r'\b(must|should|need to|required to|important to)\b', re.I),
            re.compile(r'\b(significant|notable|remarkable|crucial|vital)\b', re.I),
        ]

    def extract(
        self,
        text: str,
        max_points: int = 10,
        method: str = "tfidf",
    ) -> List[KeyPoint]:
        sentences = self._processor.split_sentences(text)
        doc_freqs = self._processor.word_frequencies(text)

        scored: List[KeyPoint] = []
        for i, sentence in enumerate(sentences):
            score = 0.0

            for pattern in self._key_patterns:
                if pattern.search(sentence):
                    score += 0.3
                    break

            if method == "tfidf":
                score += self._processor.tfidf_score(sentence, doc_freqs)
            score += self._processor.position_score(i, len(sentences)) * 0.3

            words = sentence.split()
            if words and words[-1].endswith("."):
                score += 0.05

            category = "general"
            for pattern in self._key_patterns:
                if pattern.search(sentence):
                    category = "keyword"
                    break

            scored.append(KeyPoint(
                text=sentence,
                score=score,
                source_sentence=sentence,
                position=i,
                category=category,
            ))

        scored.sort(key=lambda x: x.score, reverse=True)
        return scored[:max_points]

    def extract_definitions(self, text: str) -> List[KeyPoint]:
        patterns = [
            re.compile(r'(\b\w+\b)\s+(?:is|are|refers to|means|defined as)\s+(.+?)(?:\.|$)', re.I),
            re.compile(r'(?:definition|define|defined as)\s*[:\-]\s*(.+?)(?:\.|$)', re.I),
        ]
        points: List[KeyPoint] = []
        for pattern in patterns:
            for match in pattern.finditer(text):
                text_content = match.group(0).strip()
                points.append(KeyPoint(
                    text=text_content, score=0.8, category="definition"
                ))
        return points

    def extract_action_items(self, text: str) -> List[KeyPoint]:
        patterns = [
            re.compile(r'(?:todo|action item|task|action)\s*[:\-]\s*(.+?)(?:\.|$)', re.I),
            re.compile(r'(?:must|should|need to|required to|have to)\s+(.+?)(?:\.|$)', re.I),
        ]
        points: List[KeyPoint] = []
        for pattern in patterns:
            for match in pattern.finditer(text):
                text_content = match.group(0).strip()
                points.append(KeyPoint(
                    text=text_content, score=0.7, category="action_item"
                ))
        return points


class DocumentSummarizer:
    """
    Multi-method document summarizer.

    Provides extractive, TF-IDF, lead-N, sentence-rank, and hybrid
    summarization with key point extraction and section detection.
    """

    def __init__(self, config: DocumentSummaryConfig | None = None) -> None:
        self._config = config or DocumentSummaryConfig()
        self._extractive = ExtractiveSummarizer(self._config)
        self._tfidf = TFIDFSummarizer(self._config)
        self._lead_n = LeadNSummarizer(self._config)
        self._sentence_rank = SentenceRankSummarizer(self._config)
        self._key_point_extractor = KeyPointExtractor()
        self._processor = SentenceProcessor()
        self._summary_count = 0
        self._total_chars_processed = 0
        logger.info(
            "DocumentSummarizer initialized: method=%s, max_length=%d",
            self._config.method.name,
            self._config.max_summary_length,
        )

    @property
    def config(self) -> DocumentSummaryConfig:
        return self._config

    @config.setter
    def config(self, value: DocumentSummaryConfig) -> None:
        self._config = value
        self._extractive = ExtractiveSummarizer(value)
        self._tfidf = TFIDFSummarizer(value)
        self._lead_n = LeadNSummarizer(value)
        self._sentence_rank = SentenceRankSummarizer(value)

    @property
    def stats(self) -> Dict[str, Any]:
        return {
            "total_summaries": self._summary_count,
            "total_chars_processed": self._total_chars_processed,
            "method": self._config.method.name,
        }

    def _detect_sections(self, text: str) -> Dict[str, str]:
        sections: Dict[str, str] = {}
        heading_pattern = re.compile(r'^(#{1,6})\s+(.+)$', re.MULTILINE)
        matches = list(heading_pattern.finditer(text))

        if not matches:
            sections["body"] = text
            return sections

        if matches[0].start() > 0:
            sections["preamble"] = text[: matches[0].start()].strip()

        for i, match in enumerate(matches):
            heading = match.group(2).strip()
            start = match.end()
            end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
            sections[heading] = text[start:end].strip()

        return sections

    def _deduplicate_sentences(
        self, sentences: List[str], threshold: float = 0.8
    ) -> List[str]:
        if not sentences:
            return []
        unique: List[str] = [sentences[0]]
        for sentence in sentences[1:]:
            is_dup = False
            for existing in unique:
                if self._processor.similarity(sentence, existing) >= threshold:
                    is_dup = True
                    break
            if not is_dup:
                unique.append(sentence)
        return unique

    def summarize(
        self,
        text: str,
        method: SummaryMethod | None = None,
    ) -> DocumentSummaryResult:
        start = time.time()
        self._summary_count += 1
        self._total_chars_processed += len(text)

        method = method or self._config.method

        if method == SummaryMethod.EXTRACTIVE:
            summary, key_points = self._extractive.summarize(text)
        elif method == SummaryMethod.TFIDF_BASED:
            summary, key_points = self._tfidf.summarize(text)
        elif method == SummaryMethod.LEAD_N:
            summary, key_points = self._lead_n.summarize(text)
        elif method == SummaryMethod.SENTENCE_RANK:
            summary, key_points = self._sentence_rank.summarize(text)
        elif method == SummaryMethod.HYBRID:
            ext_summary, ext_kp = self._extractive.summarize(text)
            tf_summary, tf_kp = self._tfidf.summarize(text)
            all_kp = ext_kp + tf_kp
            all_kp.sort(key=lambda x: x.score, reverse=True)
            seen: Set[str] = set()
            unique_kp: List[KeyPoint] = []
            for kp in all_kp:
                if kp.text not in seen:
                    seen.add(kp.text)
                    unique_kp.append(kp)
            key_points = unique_kp[: self._config.max_key_points]
            summary_parts = [kp.text for kp in key_points[: self._config.sentence_count]]
            summary = " ".join(summary_parts)
        else:
            summary, key_points = self._extractive.summarize(text)

        if self._config.deduplicate_sentences:
            sentences = self._processor.split_sentences(summary)
            sentences = self._deduplicate_sentences(
                sentences, self._config.dedup_threshold
            )
            summary = " ".join(sentences)

        summary = summary[: self._config.max_summary_length]

        if self._config.include_key_points and not key_points:
            key_points = self._key_point_extractor.extract(
                text, self._config.max_key_points
            )

        sections = self._detect_sections(text) if self._config.preserve_structure else {}

        elapsed = (time.time() - start) * 1000

        return DocumentSummaryResult(
            summary=summary,
            key_points=key_points,
            method_used=method,
            original_length=len(text),
            summary_length=len(summary),
            compression_ratio=len(summary) / max(len(text), 1),
            sentence_count=len(self._processor.split_sentences(summary)),
            duration_ms=elapsed,
            sections=sections,
        )

    def extract_key_points(
        self, text: str, max_points: int = 10
    ) -> List[KeyPoint]:
        return self._key_point_extractor.extract(text, max_points)

    def extract_definitions(self, text: str) -> List[KeyPoint]:
        return self._key_point_extractor.extract_definitions(text)

    def extract_action_items(self, text: str) -> List[KeyPoint]:
        return self._key_point_extractor.extract_action_items(text)

    def summarize_sections(self, text: str) -> Dict[str, str]:
        sections = self._detect_sections(text)
        summaries: Dict[str, str] = {}
        for heading, content in sections.items():
            result = self.summarize(content)
            summaries[heading] = result.summary
        return summaries

    def create_executive_summary(self, text: str) -> str:
        result = self.summarize(
            text,
            method=SummaryMethod.EXTRACTIVE,
        )
        key_points = self._key_point_extractor.extract(text, max_points=5)
        if key_points:
            points_text = "\n".join(f"- {kp.text}" for kp in key_points)
            return f"Executive Summary:\n\n{result.summary}\n\nKey Points:\n{points_text}"
        return result.summary
