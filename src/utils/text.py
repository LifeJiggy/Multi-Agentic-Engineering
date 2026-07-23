"""
Text splitting and processing utilities for the Multi-Agent Engineering
System.

Provides sentence-aware, paragraph-aware, and Markdown-aware text splitting,
text cleaning, normalisation, and common string helpers.
"""

from __future__ import annotations

import enum
import html
import math
import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple


import logging

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class SplitMode(enum.Enum):
    SENTENCE = "sentence"
    PARAGRAPH = "paragraph"
    WORD = "word"
    CHAR = "char"
    MARKDOWN = "markdown"
    CODE = "code"


# ---------------------------------------------------------------------------
# TextSplitter
# ---------------------------------------------------------------------------

@dataclass
class SplitConfig:
    """Configuration for ``TextSplitter``."""
    mode: SplitMode = SplitMode.SENTENCE
    chunk_size: int = 512
    chunk_overlap: int = 64
    separators: Optional[List[str]] = None
    keep_separator: bool = True
    strip_whitespace: bool = True


class TextSplitter:
    """Production-grade text splitter with multiple splitting strategies.

    Parameters
    ----------
    config:
        Split configuration.  Defaults to sentence mode with 512-char chunks.
    """

    def __init__(self, config: Optional[SplitConfig] = None) -> None:
        self.config = config or SplitConfig()

    # -- public API ---------------------------------------------------------

    def split(self, text: str) -> List[str]:
        """Split *text* according to the configured mode."""
        if not text or not text.strip():
            return []

        dispatch: Dict[SplitMode, Callable[[str], List[str]]] = {
            SplitMode.SENTENCE: self._split_sentences,
            SplitMode.PARAGRAPH: self._split_paragraphs,
            SplitMode.WORD: self._split_words,
            SplitMode.CHAR: self._split_chars,
            SplitMode.MARKDOWN: self._split_markdown,
            SplitMode.CODE: self._split_code,
        }
        raw_chunks = dispatch[self.config.mode](text)

        if self.config.strip_whitespace:
            raw_chunks = [c.strip() for c in raw_chunks]

        merged = self._merge_chunks(raw_chunks)

        if self.config.keep_separator:
            return merged

        return [self._remove_separators(c) for c in merged]

    def split_with_indices(self, text: str) -> List[Tuple[str, int, int]]:
        """Like ``split`` but returns ``(chunk, start, end)`` tuples."""
        results: List[Tuple[str, int, int]] = []
        offset = 0
        for chunk in self.split(text):
            idx = text.find(chunk, offset)
            if idx == -1:
                idx = offset
            end = idx + len(chunk)
            results.append((chunk, idx, end))
            offset = end
        return results

    # -- sentence splitting -------------------------------------------------

    @staticmethod
    def _split_sentences(text: str) -> List[str]:
        """Split on sentence boundaries (``.``, ``!``, ``?``)."""
        # handle abbreviations like "U.S.A." by protecting known patterns
        text = re.sub(r"(?<=[A-Z])\.(?=[A-Z])", "@ABBR@", text)
        # split on sentence-ending punctuation followed by whitespace or end
        parts = re.split(r"(?<=[.!?])\s+", text)
        return [p.replace("@ABBR@", ".") for p in parts if p.strip()]

    # -- paragraph splitting ------------------------------------------------

    @staticmethod
    def _split_paragraphs(text: str) -> List[str]:
        """Split on double-newlines (blank lines)."""
        return [p for p in re.split(r"\n{2,}", text) if p.strip()]

    # -- word splitting -----------------------------------------------------

    @staticmethod
    def _split_words(text: str) -> List[str]:
        return text.split()

    # -- char splitting -----------------------------------------------------

    @staticmethod
    def _split_chars(text: str) -> List[str]:
        return list(text)

    # -- markdown splitting -------------------------------------------------

    @staticmethod
    def _split_markdown(text: str) -> List[str]:
        """Split Markdown documents into sections by headings or code blocks."""
        # Split on ATX headings
        sections = re.split(r"(?=^#{1,6}\s)", text, flags=re.MULTILINE)
        result: List[str] = []
        for section in sections:
            if not section.strip():
                continue
            # further split on fenced code blocks if a section is too large
            sub = TextSplitter._split_code_within_section(section)
            result.extend(sub)
        return result

    @staticmethod
    def _split_code_within_section(text: str) -> List[str]:
        """Split a markdown section into code blocks and prose."""
        pattern = re.compile(r"^```.*?^```", re.MULTILINE | re.DOTALL)
        parts: List[str] = []
        last_end = 0
        for match in pattern.finditer(text):
            prose = text[last_end : match.start()].strip()
            if prose:
                parts.append(prose)
            parts.append(match.group().strip())
            last_end = match.end()
        trailing = text[last_end:].strip()
        if trailing:
            parts.append(trailing)
        return parts

    # -- code splitting -----------------------------------------------------

    @staticmethod
    def _split_code(text: str) -> List[str]:
        """Split code on top-level function / class boundaries."""
        pattern = re.compile(
            r"^(?=(?:def |class |async def |function |const |export ))",
            re.MULTILINE,
        )
        parts = pattern.split(text)
        return [p for p in parts if p.strip()]

    # -- chunk merging (overlap) --------------------------------------------

    def _merge_chunks(self, chunks: List[str]) -> List[str]:
        """Merge small chunks up to ``chunk_size`` with ``chunk_overlap``."""
        if self.config.chunk_size <= 0:
            return chunks

        merged: List[str] = []
        current = ""

        for chunk in chunks:
            if not current:
                current = chunk
                continue
            candidate = current + " " + chunk if self.config.keep_separator else current + chunk
            if len(candidate) <= self.config.chunk_size:
                current = candidate
            else:
                merged.append(current)
                # overlap: take the tail of the current chunk
                overlap_text = current[-self.config.chunk_overlap :] if self.config.chunk_overlap else ""
                current = (overlap_text + " " + chunk).strip() if overlap_text else chunk

        if current.strip():
            merged.append(current)
        return merged

    @staticmethod
    def _remove_separators(text: str) -> str:
        """Remove common separators (newlines, multiple spaces)."""
        text = re.sub(r"\n+", " ", text)
        text = re.sub(r"\s{2,}", " ", text)
        return text.strip()


# ---------------------------------------------------------------------------
# Text cleaning
# ---------------------------------------------------------------------------

class TextCleaner:
    """Pipeline of text cleaning transforms."""

    def __init__(self) -> None:
        self._steps: List[Callable[[str], str]] = []

    def add_step(self, fn: Callable[[str], str]) -> "TextCleaner":
        """Append a cleaning step (returns self for chaining)."""
        self._steps.append(fn)
        return self

    def clean(self, text: str) -> str:
        """Run all steps sequentially."""
        for step in self._steps:
            text = step(text)
        return text

    # -- built-in steps (static methods) ------------------------------------

    @staticmethod
    def remove_html(text: str) -> str:
        """Strip HTML tags and decode entities."""
        text = re.sub(r"<[^>]+>", "", text)
        return html.unescape(text)

    @staticmethod
    def remove_urls(text: str) -> str:
        return re.sub(r"https?://\S+", "", text)

    @staticmethod
    def remove_emails(text: str) -> str:
        return re.sub(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b", "", text)

    @staticmethod
    def collapse_whitespace(text: str) -> str:
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def normalize_unicode(text: str, form: str = "NFKC") -> str:
        """Normalise Unicode to NFC / NFKD / NFKC / NFKD."""
        return unicodedata.normalize(form, text)

    @staticmethod
    def strip_control_chars(text: str) -> str:
        """Remove ASCII control characters except newline and tab."""
        return "".join(ch for ch in text if ord(ch) >= 32 or ch in "\n\t")

    @staticmethod
    def lowercase(text: str) -> str:
        return text.lower()

    @staticmethod
    def remove_punctuation(text: str) -> str:
        """Remove all Unicode punctuation."""
        return "".join(
            ch for ch in text if unicodedata.category(ch) not in ("P", "S")
        )

    @staticmethod
    def replace_newlines(text: str, replacement: str = " ") -> str:
        return text.replace("\n", replacement)


# ---------------------------------------------------------------------------
# Text normaliser
# ---------------------------------------------------------------------------

class TextNormalizer:
    """Normalise text for search / comparison (fuzzy matching, dedup)."""

    @staticmethod
    def normalise_for_search(text: str) -> str:
        """Lower-case, strip accents, collapse whitespace, remove punctuation."""
        text = unicodedata.normalize("NFD", text)
        text = "".join(
            ch for ch in text if unicodedata.category(ch) != "Mn"
        )
        text = text.lower()
        text = re.sub(r"[^\w\s]", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    @staticmethod
    def normalise_whitespace(text: str) -> str:
        """Collapse all whitespace to single spaces and strip."""
        return re.sub(r"\s+", " ", text).strip()

    @staticmethod
    def normalise_number(text: str) -> str:
        """Replace any numeric sequence with a placeholder ``<NUM>``."""
        return re.sub(r"\d[\d,.]*", "<NUM>", text)

    @staticmethod
    def fingerprint(text: str) -> str:
        """Produce a deterministic fingerprint for deduplication."""
        import hashlib
        normalised = TextNormalizer.normalise_for_search(text)
        return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# String helpers
# ---------------------------------------------------------------------------

def truncate(text: str, max_length: int, suffix: str = "...") -> str:
    """Truncate *text* to *max_length* characters, appending *suffix*."""
    if len(text) <= max_length:
        return text
    return text[: max_length - len(suffix)] + suffix


def word_count(text: str) -> int:
    """Return whitespace-delimited word count."""
    return len(text.split())


def char_count(text: str, ignore_whitespace: bool = False) -> int:
    """Character count, optionally ignoring whitespace."""
    if ignore_whitespace:
        return len(re.sub(r"\s", "", text))
    return len(text)


def sentence_count(text: str) -> int:
    """Approximate sentence count based on terminal punctuation."""
    return max(1, len(re.split(r"[.!?]+", text)) - 1) if text.strip() else 0


def paragraph_count(text: str) -> int:
    """Count non-empty paragraphs separated by blank lines."""
    return len([p for p in re.split(r"\n{2,}", text) if p.strip()])


def extract_between(
    text: str,
    start: str,
    end: str,
    include_markers: bool = False,
) -> List[str]:
    """Extract all substrings between *start* and *end* markers."""
    escaped_start = re.escape(start)
    escaped_end = re.escape(end)
    if include_markers:
        pattern = rf"{escaped_start}(.+?){escaped_end}"
    else:
        pattern = rf"{escaped_start}(.+?){escaped_end}"
    return re.findall(pattern, text, re.DOTALL)


def wrap_text(text: str, width: int = 80) -> str:
    """Word-wrap *text* to *width* characters per line."""
    import textwrap
    return textwrap.fill(text, width=width)


def dedent(text: str) -> str:
    """Remove common leading whitespace from every line."""
    import textwrap
    return textwrap.dedent(text)


def indent(text: str, prefix: str = "  ") -> str:
    """Indent every line with *prefix*."""
    import textwrap
    return textwrap.indent(text, prefix)


def slugify(text: str, separator: str = "-") -> str:
    """Convert text to a URL / filesystem safe slug."""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", separator, text)
    return text.strip(separator)


def camel_to_snake(name: str) -> str:
    """Convert CamelCase to snake_case."""
    name = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()


def snake_to_camel(name: str) -> str:
    """Convert snake_case to CamelCase."""
    return "".join(word.capitalize() for word in name.split("_"))


# ---------------------------------------------------------------------------
# Diff helpers
# ---------------------------------------------------------------------------

def word_diff(a: str, b: str) -> List[Tuple[str, str]]:
    """Simple word-level diff returning ``[('+', word), ('-', word), ...]``."""
    import difflib
    diff = difflib.unified_diff(a.split(), b.split(), lineterm="")
    result: List[Tuple[str, str]] = []
    for line in diff:
        if line.startswith("+++") or line.startswith("---"):
            continue
        if line.startswith("+"):
            result.append(("+", line[1:]))
        elif line.startswith("-"):
            result.append(("-", line[1:]))
        else:
            result.append((" ", line))
    return result


# ---------------------------------------------------------------------------
# Semantic chunking
# ---------------------------------------------------------------------------

class SemanticChunker:
    """Split text into semantically meaningful chunks based on sentence
    similarity.  Uses a simple TF-IDF heuristic instead of embeddings
    to stay dependency-free.

    Parameters
    ----------
    max_chunk_tokens:
        Approximate maximum tokens per chunk (1 token ~ 4 chars).
    similarity_threshold:
        Merge adjacent sentences if their cosine similarity >= threshold.
    """

    def __init__(
        self,
        max_chunk_tokens: int = 256,
        similarity_threshold: float = 0.3,
    ) -> None:
        self.max_chunk_tokens = max_chunk_tokens
        self.similarity_threshold = similarity_threshold

    def chunk(self, text: str) -> List[str]:
        """Split *text* into semantic chunks."""
        sentences = TextSplitter._split_sentences(text)
        if not sentences:
            return []

        # build simple bag-of-words vectors
        vocab: Dict[str, int] = {}
        doc_freq: Dict[str, int] = {}
        sentence_tokens: List[List[int]] = []

        for sent in sentences:
            words = re.findall(r"\w+", sent.lower())
            tokens: List[int] = []
            seen: set = set()
            for w in words:
                if w not in vocab:
                    vocab[w] = len(vocab)
                idx = vocab[w]
                tokens.append(idx)
                if idx not in seen:
                    seen.add(idx)
                    doc_freq[idx] = doc_freq.get(idx, 0) + 1
            sentence_tokens.append(tokens)

        n_docs = len(sentences)
        idf: Dict[int, float] = {
            idx: math.log(n_docs / (freq + 1))
            for idx, freq in doc_freq.items()
        }

        def _vector(tokens: List[int]) -> Dict[int, float]:
            tf: Dict[int, float] = {}
            for t in tokens:
                tf[t] = tf.get(t, 0) + 1
            length = len(tokens) or 1
            return {t: (v / length) * idf.get(t, 1.0) for t, v in tf.items()}

        def _cosine(a: Dict[int, float], b: Dict[int, float]) -> float:
            common = set(a) & set(b)
            if not common:
                return 0.0
            dot = sum(a[k] * b[k] for k in common)
            norm_a = math.sqrt(sum(v * v for v in a.values())) or 1.0
            norm_b = math.sqrt(sum(v * v for v in b.values())) or 1.0
            return dot / (norm_a * norm_b)

        vectors = [_vector(t) for t in sentence_tokens]

        chunks: List[str] = []
        current = [sentences[0]]

        for i in range(1, len(sentences)):
            sim = _cosine(vectors[i - 1], vectors[i])
            candidate = " ".join(current + [sentences[i]])
            approx_tokens = len(candidate) // 4

            if sim >= self.similarity_threshold and approx_tokens <= self.max_chunk_tokens:
                current.append(sentences[i])
            else:
                chunks.append(" ".join(current))
                current = [sentences[i]]

        if current:
            chunks.append(" ".join(current))
        return chunks


# ---------------------------------------------------------------------------
# Text similarity
# ---------------------------------------------------------------------------

class TextSimilarity:
    """Simple text similarity measures (no ML dependencies)."""

    @staticmethod
    def jaccard(a: str, b: str) -> float:
        """Jaccard similarity of word sets."""
        set_a = set(a.lower().split())
        set_b = set(b.lower().split())
        if not set_a and not set_b:
            return 1.0
        intersection = set_a & set_b
        union = set_a | set_b
        return len(intersection) / len(union) if union else 0.0

    @staticmethod
    def levenshtein_distance(a: str, b: str) -> int:
        """Compute the Levenshtein edit distance between two strings."""
        if len(a) < len(b):
            return TextSimilarity.levenshtein_distance(b, a)
        if not b:
            return len(a)
        prev_row = list(range(len(b) + 1))
        for i, ca in enumerate(a):
            curr_row = [i + 1]
            for j, cb in enumerate(b):
                cost = 0 if ca == cb else 1
                curr_row.append(
                    min(
                        curr_row[j] + 1,
                        prev_row[j + 1] + 1,
                        prev_row[j] + cost,
                    )
                )
            prev_row = curr_row
        return prev_row[-1]

    @staticmethod
    def levenshtein_similarity(a: str, b: str) -> float:
        """Normalised Levenshtein similarity (0.0 to 1.0)."""
        max_len = max(len(a), len(b))
        if max_len == 0:
            return 1.0
        return 1.0 - TextSimilarity.levenshtein_distance(a, b) / max_len

    @staticmethod
    def ngram_overlap(a: str, b: str, n: int = 2) -> float:
        """Character n-gram overlap coefficient."""
        def _ngrams(s: str) -> set:
            return {s[i : i + n] for i in range(len(s) - n + 1)}
        ng_a = _ngrams(a.lower())
        ng_b = _ngrams(b.lower())
        if not ng_a and not ng_b:
            return 1.0
        return len(ng_a & ng_b) / max(len(ng_a | ng_b), 1)

    @staticmethod
    def longest_common_subsequence(a: str, b: str) -> str:
        """Return the longest common subsequence string."""
        m, n = len(a), len(b)
        dp = [[0] * (n + 1) for _ in range(m + 1)]
        for i in range(1, m + 1):
            for j in range(1, n + 1):
                if a[i - 1] == b[j - 1]:
                    dp[i][j] = dp[i - 1][j - 1] + 1
                else:
                    dp[i][j] = max(dp[i - 1][j], dp[i][j - 1])
        # backtrack
        i, j = m, n
        result: List[str] = []
        while i > 0 and j > 0:
            if a[i - 1] == b[j - 1]:
                result.append(a[i - 1])
                i -= 1
                j -= 1
            elif dp[i - 1][j] > dp[i][j - 1]:
                i -= 1
            else:
                j -= 1
        return "".join(reversed(result))


# ---------------------------------------------------------------------------
# Keyword extraction
# ---------------------------------------------------------------------------

def extract_keywords(text: str, top_n: int = 10) -> List[Tuple[str, float]]:
    """Extract the top-N keywords from *text* using TF-IDF-like scoring
    (single-document, no corpus needed).

    Returns
    -------
    List[Tuple[str, float]]
        ``(keyword, score)`` pairs sorted descending.
    """
    import math as _m
    words = re.findall(r"\w+", text.lower())
    # filter stopwords
    stopwords = {
        "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "shall",
        "should", "may", "might", "must", "can", "could", "i", "you", "he",
        "she", "it", "we", "they", "me", "him", "her", "us", "them", "my",
        "your", "his", "its", "our", "their", "and", "or", "but", "if",
        "then", "else", "when", "at", "by", "for", "in", "of", "on", "to",
        "with", "from", "as", "into", "through", "during", "before", "after",
        "above", "below", "between", "out", "off", "over", "under", "again",
        "not", "no", "nor", "so", "too", "very", "just", "also", "than",
        "this", "that", "these", "those", "what", "which", "who", "whom",
    }
    filtered = [w for w in words if w not in stopwords and len(w) > 1]
    if not filtered:
        return []

    tf: Dict[str, int] = {}
    for w in filtered:
        tf[w] = tf.get(w, 0) + 1

    total = len(filtered)
    scored = [
        (w, (count / total) * _m.log(total / (count + 1) + 1))
        for w, count in tf.items()
    ]
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:top_n]


# ---------------------------------------------------------------------------
# Text summarisation (extractive)
# ---------------------------------------------------------------------------

def extractive_summary(text: str, sentence_count: int = 3) -> str:
    """Produce a simple extractive summary by selecting the most important
    sentences based on word-frequency scoring."""
    sentences = TextSplitter._split_sentences(text)
    if len(sentences) <= sentence_count:
        return text

    # word frequency (excluding stopwords)
    words = re.findall(r"\w+", text.lower())
    freq: Dict[str, int] = {}
    for w in words:
        freq[w] = freq.get(w, 0) + 1

    # score each sentence
    scored: List[Tuple[int, float]] = []
    for idx, sent in enumerate(sentences):
        sent_words = re.findall(r"\w+", sent.lower())
        score = sum(freq.get(w, 0) for w in sent_words) / max(len(sent_words), 1)
        scored.append((idx, score))

    # select top N by score, preserving original order
    top_indices = sorted(
        [idx for idx, _ in sorted(scored, key=lambda x: x[1], reverse=True)[:sentence_count]]
    )
    return " ".join(sentences[i] for i in top_indices)


# ---------------------------------------------------------------------------
# Template rendering (simple string interpolation)
# ---------------------------------------------------------------------------

def render_template(template: str, variables: Dict[str, Any]) -> str:
    """Replace ``{{key}}`` placeholders with values from *variables*.

    Unknown keys are left as-is.
    """
    def _replacer(match: re.Match) -> str:
        key = match.group(1).strip()
        value = variables.get(key, match.group(0))
        return str(value)

    return re.sub(r"\{\{(.+?)\}\}", _replacer, template)


# ---------------------------------------------------------------------------
# Highlight / search snippet
# ---------------------------------------------------------------------------

def highlight_terms(text: str, terms: List[str], marker: str = "**") -> str:
    """Wrap occurrences of *terms* in *text* with *marker* (default bold)."""
    for term in sorted(terms, key=len, reverse=True):
        pattern = re.compile(re.escape(term), re.IGNORECASE)
        text = pattern.sub(f"{marker}\\g<0>{marker}", text)
    return text


def search_snippet(
    text: str,
    query: str,
    context_chars: int = 100,
    max_snippets: int = 3,
) -> List[str]:
    """Return up to *max_snippets* context windows around occurrences of *query*."""
    lower_text = text.lower()
    lower_query = query.lower()
    snippets: List[str] = []
    start = 0
    while len(snippets) < max_snippets:
        idx = lower_text.find(lower_query, start)
        if idx == -1:
            break
        lo = max(0, idx - context_chars)
        hi = min(len(text), idx + len(query) + context_chars)
        snippet = ("..." if lo > 0 else "") + text[lo:hi] + ("..." if hi < len(text) else "")
        snippets.append(snippet)
        start = idx + len(query)
    return snippets
