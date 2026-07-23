"""
Document Chunking for RAG Pipeline.

Provides fixed-size, sentence-aware, semantic, and recursive chunking strategies
with overlap support for optimal retrieval performance.
"""

from __future__ import annotations

import hashlib
import logging
import re
import uuid
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


class ChunkingStrategy(Enum):
    """Available document chunking strategies."""
    FIXED_SIZE = auto()
    SENTENCE = auto()
    SEMANTIC = auto()
    RECURSIVE = auto()
    PARAGRAPH = auto()
    MARKDOWN = auto()
    CODE = auto()
    CUSTOM = auto()


@dataclass
class ChunkingConfig:
    """Configuration for document chunking."""
    strategy: ChunkingStrategy = ChunkingStrategy.RECURSIVE
    chunk_size: int = 512
    overlap: int = 64
    min_chunk_size: int = 50
    max_chunk_size: int = 2048
    sentence_split_chars: str = ".!?\n"
    paragraph_split_chars: str = "\n\n"
    semantic_threshold: float = 0.5
    preserve_whitespace: bool = True
    strip_metadata: bool = True
    add_overlap_markers: bool = False
    overlap_prefix: str = "... "
    overlap_suffix: str = " ..."
    custom_splitter: Callable[[str, int], List[str]] | None = None


@dataclass
class ChunkMetadata:
    """Metadata attached to a document chunk."""
    doc_id: str = ""
    chunk_index: int = 0
    chunk_total: int = 0
    start_offset: int = 0
    end_offset: int = 0
    strategy: str = ""
    source_file: str = ""
    section_header: str = ""
    char_count: int = 0
    word_count: int = 0
    has_overlap: bool = False
    custom: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "chunk_index": self.chunk_index,
            "chunk_total": self.chunk_total,
            "start_offset": self.start_offset,
            "end_offset": self.end_offset,
            "strategy": self.strategy,
            "source_file": self.source_file,
            "section_header": self.section_header,
            "char_count": self.char_count,
            "word_count": self.word_count,
            "has_overlap": self.has_overlap,
            **self.custom,
        }


@dataclass
class DocumentChunk:
    """A chunk of a document ready for embedding and retrieval."""
    content: str
    chunk_id: str = ""
    doc_id: str = ""
    metadata: ChunkMetadata | None = None
    embedding: List[float] | None = None
    token_count: int = 0

    def __post_init__(self) -> None:
        if not self.chunk_id:
            content_hash = hashlib.md5(self.content.encode()).hexdigest()[:12]
            self.chunk_id = f"chunk_{content_hash}_{uuid.uuid4().hex[:6]}"
        if self.token_count == 0:
            self.token_count = max(1, len(self.content) // 4)


class TextSplitter:
    """Low-level text splitting utilities."""

    _SENTENCE_END = re.compile(r'(?<=[.!?])\s+')
    _PARAGRAPH_BREAK = re.compile(r'\n\s*\n')
    _WHITESPACE = re.compile(r'\s+')
    _MARKDOWN_HEADER = re.compile(r'^(#{1,6})\s+(.+)$', re.MULTILINE)
    _CODE_BLOCK = re.compile(r'```[\s\S]*?```', re.MULTILINE)
    _MARKDOWN_SEPARATORS = ["\n## ", "\n### ", "\n#### ", "\n\n", "\n", ". ", " "]
    _RECURSIVE_SEPARATORS = ["\n\n", "\n", ". ", "! ", "? ", ", ", " ", ""]

    @classmethod
    def split_fixed(cls, text: str, chunk_size: int, overlap: int) -> List[Tuple[str, int, int]]:
        chunks: List[Tuple[str, int, int]] = []
        start = 0
        while start < len(text):
            end = min(start + chunk_size, len(text))
            chunk_text = text[start:end]
            if chunk_text.strip():
                chunks.append((chunk_text, start, end))
            if end >= len(text):
                break
            start = end - overlap
            if start <= (chunks[-1][1] if chunks else 0):
                start = end
        return chunks

    @classmethod
    def split_sentences(cls, text: str) -> List[str]:
        sentences = cls._SENTENCE_END.split(text)
        return [s.strip() for s in sentences if s.strip()]

    @classmethod
    def split_paragraphs(cls, text: str) -> List[str]:
        paragraphs = cls._PARAGRAPH_BREAK.split(text)
        return [p.strip() for p in paragraphs if p.strip()]

    @classmethod
    def split_by_separators(cls, text: str, separators: List[str]) -> List[str]:
        if not separators:
            return [text]
        sep = separators[0]
        parts = text.split(sep)
        result: List[str] = []
        for part in parts:
            if len(part.strip()) == 0:
                continue
            if len(part) > 512 and len(separators) > 1:
                result.extend(cls.split_by_separators(part, separators[1:]))
            else:
                result.append(part.strip())
        return result

    @classmethod
    def split_semantic(cls, text: str, threshold: float = 0.5) -> List[str]:
        paragraphs = cls.split_paragraphs(text)
        if len(paragraphs) <= 1:
            return [text]

        merged: List[str] = []
        current = paragraphs[0]
        for i in range(1, len(paragraphs)):
            similarity = cls._simple_similarity(current, paragraphs[i])
            if similarity < threshold:
                merged.append(current)
                current = paragraphs[i]
            else:
                current = current + "\n\n" + paragraphs[i]
        if current.strip():
            merged.append(current)
        return merged

    @classmethod
    def _simple_similarity(cls, a: str, b: str) -> float:
        words_a = set(a.lower().split())
        words_b = set(b.lower().split())
        if not words_a or not words_b:
            return 0.0
        intersection = words_a & words_b
        union = words_a | words_b
        return len(intersection) / len(union) if union else 0.0

    @classmethod
    def split_markdown(cls, text: str) -> List[Tuple[str, str]]:
        sections: List[Tuple[str, str]] = []
        current_header = ""
        current_content: List[str] = []
        for line in text.split("\n"):
            header_match = cls._MARKDOWN_HEADER.match(line)
            if header_match:
                if current_content:
                    sections.append((current_header, "\n".join(current_content)))
                current_header = header_match.group(2).strip()
                current_content = [line]
            else:
                current_content.append(line)
        if current_content:
            sections.append((current_header, "\n".join(current_content)))
        return sections

    @classmethod
    def merge_small_chunks(cls, chunks: List[str], min_size: int, max_size: int) -> List[str]:
        if not chunks:
            return []
        merged: List[str] = []
        current = chunks[0]
        for i in range(1, len(chunks)):
            if len(current) + len(chunks[i]) + 1 <= max_size:
                current = current + "\n\n" + chunks[i]
            else:
                if len(current) >= min_size:
                    merged.append(current)
                else:
                    if merged:
                        merged[-1] = merged[-1] + "\n\n" + current
                    else:
                        merged.append(current)
                current = chunks[i]
        if current.strip():
            if merged and len(current) < min_size and len(merged[-1]) + len(current) + 1 <= max_size:
                merged[-1] = merged[-1] + "\n\n" + current
            else:
                merged.append(current)
        return merged


class DocumentChunker:
    """
    Chunks documents into smaller pieces for RAG embedding and retrieval.

    Supports multiple chunking strategies: fixed-size, sentence-aware,
    semantic, recursive, paragraph, markdown-aware, and code-aware.
    """

    def __init__(self, config: ChunkingConfig | None = None) -> None:
        self._config = config or ChunkingConfig()
        self._splitter = TextSplitter()
        self._chunk_count = 0
        self._doc_count = 0
        logger.info(
            "DocumentChunker initialized: strategy=%s, chunk_size=%d, overlap=%d",
            self._config.strategy.name,
            self._config.chunk_size,
            self._config.overlap,
        )

    @property
    def config(self) -> ChunkingConfig:
        return self._config

    @config.setter
    def config(self, value: ChunkingConfig) -> None:
        self._config = value

    @property
    def stats(self) -> Dict[str, int]:
        return {"chunk_count": self._chunk_count, "doc_count": self._doc_count}

    def _make_doc_id(self, text: str, source: str = "") -> str:
        h = hashlib.md5((source + text[:500]).encode()).hexdigest()[:10]
        return f"doc_{h}"

    def _create_metadata(
        self,
        doc_id: str,
        index: int,
        total: int,
        start: int,
        end: int,
        text: str,
        source: str = "",
        header: str = "",
        strategy: str = "",
    ) -> ChunkMetadata:
        return ChunkMetadata(
            doc_id=doc_id,
            chunk_index=index,
            chunk_total=total,
            start_offset=start,
            end_offset=end,
            strategy=strategy or self._config.strategy.name,
            source_file=source,
            section_header=header,
            char_count=len(text),
            word_count=len(text.split()),
        )

    def _apply_overlap(self, text: str, prev_text: str | None = None, next_text: str | None = None) -> str:
        if not self._config.overlap or not prev_text:
            return text
        overlap_chars = self._config.overlap * 4
        overlap_text = prev_text[-overlap_chars:] if len(prev_text) > overlap_chars else prev_text
        return self._config.overlap_prefix + overlap_text + self._config.overlap_suffix + text

    def chunk_fixed(self, text: str, doc_id: str = "", source: str = "") -> List[DocumentChunk]:
        doc_id = doc_id or self._make_doc_id(text, source)
        raw_chunks = self._splitter.split_fixed(
            text, self._config.chunk_size, self._config.overlap
        )
        chunks: List[DocumentChunk] = []
        total = len(raw_chunks)
        for i, (chunk_text, start, end) in enumerate(raw_chunks):
            if len(chunk_text.strip()) < self._config.min_chunk_size:
                continue
            meta = self._create_metadata(doc_id, i, total, start, end, chunk_text, source)
            chunks.append(DocumentChunk(content=chunk_text, doc_id=doc_id, metadata=meta))
        self._chunk_count += len(chunks)
        self._doc_count += 1
        return chunks

    def chunk_sentence(self, text: str, doc_id: str = "", source: str = "") -> List[DocumentChunk]:
        doc_id = doc_id or self._make_doc_id(text, source)
        sentences = self._splitter.split_sentences(text)
        chunks: List[DocumentChunk] = []
        current_chunk: List[str] = []
        current_length = 0
        offset = 0
        chunk_index = 0

        for sentence in sentences:
            sentence_len = len(sentence)
            if current_length + sentence_len > self._config.chunk_size and current_chunk:
                chunk_text = " ".join(current_chunk)
                meta = self._create_metadata(
                    doc_id, chunk_index, 0, offset, offset + len(chunk_text), chunk_text, source
                )
                chunks.append(DocumentChunk(content=chunk_text, doc_id=doc_id, metadata=meta))
                chunk_index += 1
                keep = max(0, len(current_chunk) - self._config.overlap // 50)
                current_chunk = current_chunk[keep:]
                current_length = sum(len(s) for s in current_chunk)
                offset += len(chunk_text)
            current_chunk.append(sentence)
            current_length += sentence_len

        if current_chunk:
            chunk_text = " ".join(current_chunk)
            meta = self._create_metadata(
                doc_id, chunk_index, chunk_index + 1, offset, offset + len(chunk_text), chunk_text, source
            )
            chunks.append(DocumentChunk(content=chunk_text, doc_id=doc_id, metadata=meta))

        total = len(chunks)
        for c in chunks:
            if c.metadata:
                c.metadata.chunk_total = total

        self._chunk_count += len(chunks)
        self._doc_count += 1
        return chunks

    def chunk_paragraph(self, text: str, doc_id: str = "", source: str = "") -> List[DocumentChunk]:
        doc_id = doc_id or self._make_doc_id(text, source)
        paragraphs = self._splitter.split_paragraphs(text)
        merged = self._splitter.merge_small_chunks(
            paragraphs, self._config.min_chunk_size, self._config.chunk_size
        )
        chunks: List[DocumentChunk] = []
        offset = 0
        for i, para in enumerate(merged):
            meta = self._create_metadata(
                doc_id, i, len(merged), offset, offset + len(para), para, source
            )
            chunks.append(DocumentChunk(content=para, doc_id=doc_id, metadata=meta))
            offset += len(para) + 2

        self._chunk_count += len(chunks)
        self._doc_count += 1
        return chunks

    def chunk_semantic(self, text: str, doc_id: str = "", source: str = "") -> List[DocumentChunk]:
        doc_id = doc_id or self._make_doc_id(text, source)
        sections = self._splitter.split_semantic(text, self._config.semantic_threshold)
        chunks: List[DocumentChunk] = []
        offset = 0
        for i, section in enumerate(sections):
            if len(section) > self._config.max_chunk_size:
                sub_chunks = self.chunk_fixed(section, doc_id, source)
                for sc in sub_chunks:
                    if sc.metadata:
                        sc.metadata.start_offset += offset
                        sc.metadata.end_offset += offset
                    chunks.append(sc)
                offset += len(section)
            else:
                meta = self._create_metadata(
                    doc_id, i, len(sections), offset, offset + len(section), section, source
                )
                chunks.append(DocumentChunk(content=section, doc_id=doc_id, metadata=meta))
                offset += len(section) + 2

        self._chunk_count += len(chunks)
        self._doc_count += 1
        return chunks

    def chunk_recursive(self, text: str, doc_id: str = "", source: str = "") -> List[DocumentChunk]:
        doc_id = doc_id or self._make_doc_id(text, source)
        raw_chunks = self._splitter.split_by_separators(text, self._splitter._RECURSIVE_SEPARATORS)
        adjusted: List[str] = []
        for chunk in raw_chunks:
            if len(chunk) > self._config.max_chunk_size:
                sub = self._splitter.split_by_separators(chunk, self._splitter._RECURSIVE_SEPARATORS[1:])
                adjusted.extend(sub)
            else:
                adjusted.append(chunk)

        merged = self._splitter.merge_small_chunks(
            adjusted, self._config.min_chunk_size, self._config.chunk_size
        )
        chunks: List[DocumentChunk] = []
        offset = 0
        for i, chunk_text in enumerate(merged):
            meta = self._create_metadata(
                doc_id, i, len(merged), offset, offset + len(chunk_text), chunk_text, source,
                strategy="recursive"
            )
            chunks.append(DocumentChunk(content=chunk_text, doc_id=doc_id, metadata=meta))
            offset += len(chunk_text) + 2

        self._chunk_count += len(chunks)
        self._doc_count += 1
        return chunks

    def chunk_markdown(self, text: str, doc_id: str = "", source: str = "") -> List[DocumentChunk]:
        doc_id = doc_id or self._make_doc_id(text, source)
        sections = self._splitter.split_markdown(text)
        chunks: List[DocumentChunk] = []
        offset = 0
        for i, (header, content) in enumerate(sections):
            if len(content) > self._config.chunk_size:
                sub_chunks = self.chunk_fixed(content, doc_id, source)
                for sc in sub_chunks:
                    if sc.metadata:
                        sc.metadata.section_header = header
                        sc.metadata.start_offset += offset
                        sc.metadata.end_offset += offset
                    chunks.append(sc)
            else:
                meta = self._create_metadata(
                    doc_id, i, len(sections), offset, offset + len(content), content, source,
                    header=header, strategy="markdown"
                )
                chunks.append(DocumentChunk(content=content, doc_id=doc_id, metadata=meta))
            offset += len(content) + 2

        self._chunk_count += len(chunks)
        self._doc_count += 1
        return chunks

    def chunk(self, text: str, doc_id: str = "", source: str = "", strategy: ChunkingStrategy | None = None) -> List[DocumentChunk]:
        strat = strategy or self._config.strategy
        if strat == ChunkingStrategy.FIXED_SIZE:
            return self.chunk_fixed(text, doc_id, source)
        elif strat == ChunkingStrategy.SENTENCE:
            return self.chunk_sentence(text, doc_id, source)
        elif strat == ChunkingStrategy.PARAGRAPH:
            return self.chunk_paragraph(text, doc_id, source)
        elif strat == ChunkingStrategy.SEMANTIC:
            return self.chunk_semantic(text, doc_id, source)
        elif strat == ChunkingStrategy.MARKDOWN:
            return self.chunk_markdown(text, doc_id, source)
        elif strat == ChunkingStrategy.CUSTOM and self._config.custom_splitter:
            return self._chunk_custom(text, doc_id, source)
        else:
            return self.chunk_recursive(text, doc_id, source)

    def _chunk_custom(self, text: str, doc_id: str, source: str) -> List[DocumentChunk]:
        doc_id = doc_id or self._make_doc_id(text, source)
        splitter = self._config.custom_splitter
        if splitter is None:
            return self.chunk_recursive(text, doc_id, source)
        raw = splitter(text, self._config.chunk_size)
        chunks: List[DocumentChunk] = []
        offset = 0
        for i, chunk_text in enumerate(raw):
            meta = self._create_metadata(
                doc_id, i, len(raw), offset, offset + len(chunk_text), chunk_text, source,
                strategy="custom"
            )
            chunks.append(DocumentChunk(content=chunk_text, doc_id=doc_id, metadata=meta))
            offset += len(chunk_text) + 2
        self._chunk_count += len(chunks)
        self._doc_count += 1
        return chunks

    def chunk_documents(self, documents: List[str], source: str = "") -> List[DocumentChunk]:
        all_chunks: List[DocumentChunk] = []
        for doc in documents:
            chunks = self.chunk(doc, source=source)
            all_chunks.extend(chunks)
        return all_chunks

    def chunk_with_metadata(
        self, text: str, metadata: Dict[str, Any], strategy: ChunkingStrategy | None = None
    ) -> List[DocumentChunk]:
        doc_id = metadata.get("doc_id", self._make_doc_id(text, metadata.get("source", "")))
        source = metadata.get("source", "")
        chunks = self.chunk(text, doc_id, source, strategy)
        for chunk in chunks:
            if chunk.metadata:
                for k, v in metadata.items():
                    if k not in ("doc_id", "source"):
                        chunk.metadata.custom[k] = v
        return chunks

    def get_chunk_stats(self, chunks: List[DocumentChunk]) -> Dict[str, Any]:
        if not chunks:
            return {"count": 0}
        sizes = [len(c.content) for c in chunks]
        return {
            "count": len(chunks),
            "total_chars": sum(sizes),
            "avg_chars": sum(sizes) / len(sizes),
            "min_chars": min(sizes),
            "max_chars": max(sizes),
            "median_chars": sorted(sizes)[len(sizes) // 2],
            "unique_docs": len({c.doc_id for c in chunks if c.doc_id}),
        }
