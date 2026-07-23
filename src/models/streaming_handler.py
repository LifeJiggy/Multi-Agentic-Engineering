"""
Streaming Handler - Process streaming LLM responses with chunk aggregation, SSE parsing, timeout handling.

This module provides the StreamingHandler class for processing streaming responses from
LLM providers, including chunk aggregation, Server-Sent Events parsing, timeout handling,
and partial response recovery.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Union

logger = logging.getLogger(__name__)


class StreamState(Enum):
    """Current state of the streaming handler."""

    IDLE = "idle"
    STREAMING = "streaming"
    COMPLETED = "completed"
    ERROR = "error"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


@dataclass
class StreamChunk:
    """A single chunk from a streaming response."""

    text: str
    index: int
    finish_reason: Optional[str] = None
    usage: Optional[Dict[str, int]] = None
    model: Optional[str] = None
    provider: Optional[str] = None
    timestamp: float = field(default_factory=time.time)
    raw: Optional[str] = None

    @property
    def is_final(self) -> bool:
        return self.finish_reason is not None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "index": self.index,
            "finish_reason": self.finish_reason,
            "usage": self.usage,
            "model": self.model,
            "provider": self.provider,
            "timestamp": self.timestamp,
        }


@dataclass
class StreamResponse:
    """Aggregated response from a streaming completion."""

    text: str
    model: str
    provider: str
    chunks: List[StreamChunk]
    usage: Dict[str, int]
    finish_reason: str
    latency_ms: float
    total_chunks: int

    @property
    def prompt_tokens(self) -> int:
        return self.usage.get("prompt_tokens", 0)

    @property
    def completion_tokens(self) -> int:
        return self.usage.get("completion_tokens", 0)

    @property
    def total_tokens(self) -> int:
        return self.usage.get("total_tokens", 0)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "model": self.model,
            "provider": self.provider,
            "usage": self.usage,
            "finish_reason": self.finish_reason,
            "latency_ms": self.latency_ms,
            "total_chunks": self.total_chunks,
        }


class SSEParser:
    """Parse Server-Sent Events format from streaming responses."""

    EVENT_PATTERN = re.compile(r"^(\w+):?\s*(.*)$", re.MULTILINE)
    DATA_PATTERN = re.compile(r"^data:\s*(.+)$", re.MULTILINE)

    @staticmethod
    def parse(raw: str) -> List[Dict[str, Any]]:
        """
        Parse raw SSE text into structured events.

        Args:
            raw: Raw SSE text with event/data lines.

        Returns:
            List of parsed event dictionaries.
        """
        events = []
        current_event: Dict[str, Any] = {}

        for line in raw.split("\n"):
            line = line.strip()

            if not line:
                if current_event:
                    events.append(current_event)
                    current_event = {}
                continue

            if line.startswith("data:"):
                data_str = line[5:].strip()
                if data_str == "[DONE]":
                    if current_event:
                        current_event["done"] = True
                    else:
                        current_event = {"done": True}
                    events.append(current_event)
                    current_event = {}
                    continue

                try:
                    data = json.loads(data_str)
                    current_event["data"] = data
                except json.JSONDecodeError:
                    current_event["raw_data"] = data_str

            elif line.startswith("event:"):
                event_type = line[6:].strip()
                current_event["event"] = event_type

            elif line.startswith("id:"):
                event_id = line[3:].strip()
                current_event["id"] = event_id

            elif line.startswith("retry:"):
                retry_str = line[6:].strip()
                try:
                    current_event["retry"] = int(retry_str)
                except ValueError:
                    pass

        if current_event:
            events.append(current_event)

        return events

    @staticmethod
    def parse_streaming_line(line: str) -> Optional[Dict[str, Any]]:
        """
        Parse a single SSE line for streaming.

        Args:
            line: Single SSE line.

        Returns:
            Parsed event dict or None.
        """
        line = line.strip()
        if not line or line.startswith(":"):
            return None

        if line.startswith("data:"):
            data_str = line[5:].strip()
            if data_str == "[DONE]":
                return {"done": True}
            try:
                return {"data": json.loads(data_str)}
            except json.JSONDecodeError:
                return {"raw_data": data_str}

        if line.startswith("event:"):
            return {"event": line[6:].strip()}

        return None


class ChunkBuffer:
    """Buffer for accumulating streaming chunks."""

    def __init__(self, max_size: int = 10000):
        self.max_size = max_size
        self._buffer: List[StreamChunk] = []
        self._text_buffer: List[str] = []
        self._total_text_length = 0

    def add(self, chunk: StreamChunk) -> None:
        self._buffer.append(chunk)
        if chunk.text:
            self._text_buffer.append(chunk.text)
            self._total_text_length += len(chunk.text)

        if len(self._buffer) > self.max_size:
            self._compact()

    def get_text(self) -> str:
        return "".join(self._text_buffer)

    def get_chunks(self) -> List[StreamChunk]:
        return list(self._buffer)

    def get_last_chunk(self) -> Optional[StreamChunk]:
        return self._buffer[-1] if self._buffer else None

    def get_usage(self) -> Dict[str, int]:
        for chunk in reversed(self._buffer):
            if chunk.usage:
                return chunk.usage
        return {
            "prompt_tokens": 0,
            "completion_tokens": len(self._text_buffer),
            "total_tokens": len(self._text_buffer),
        }

    def clear(self) -> None:
        self._buffer.clear()
        self._text_buffer.clear()
        self._total_text_length = 0

    def _compact(self) -> None:
        if len(self._buffer) > self.max_size // 2:
            keep = self._buffer[-self.max_size // 2 :]
            self._buffer = keep
            self._text_buffer = [c.text for c in keep if c.text]
            self._total_text_length = sum(len(t) for t in self._text_buffer)

    @property
    def size(self) -> int:
        return len(self._buffer)

    @property
    def text_length(self) -> int:
        return self._total_text_length


class TimeoutManager:
    """Manage stream timeouts with configurable strategies."""

    def __init__(
        self,
        total_timeout: float = 120.0,
        inactivity_timeout: float = 30.0,
        first_token_timeout: float = 30.0,
    ):
        self.total_timeout = total_timeout
        self.inactivity_timeout = inactivity_timeout
        self.first_token_timeout = first_token_timeout

        self._start_time: Optional[float] = None
        self._last_chunk_time: Optional[float] = None
        self._first_token_time: Optional[float] = None

    def start(self) -> None:
        self._start_time = time.time()
        self._last_chunk_time = time.time()
        self._first_token_time = None

    def record_chunk(self) -> None:
        self._last_chunk_time = time.time()
        if self._first_token_time is None:
            self._first_token_time = time.time()

    def is_total_timeout(self) -> bool:
        if self._start_time is None:
            return False
        return (time.time() - self._start_time) >= self.total_timeout

    def is_inactivity_timeout(self) -> bool:
        if self._last_chunk_time is None:
            return False
        return (time.time() - self._last_chunk_time) >= self.inactivity_timeout

    def is_first_token_timeout(self) -> bool:
        if self._first_token_time is not None:
            return False
        if self._start_time is None:
            return False
        return (time.time() - self._start_time) >= self.first_token_timeout

    def get_elapsed(self) -> float:
        if self._start_time is None:
            return 0.0
        return time.time() - self._start_time

    def get_time_to_first_token(self) -> Optional[float]:
        if self._first_token_time is None or self._start_time is None:
            return None
        return (self._first_token_time - self._start_time) * 1000

    def reset(self) -> None:
        self._start_time = None
        self._last_chunk_time = None
        self._first_token_time = None


class StreamTransformer:
    """Transform streaming chunks with filters and callbacks."""

    def __init__(self) -> None:
        self._transforms: List[Callable[[StreamChunk], StreamChunk]] = []
        self._filters: List[Callable[[StreamChunk], bool]] = []
        self._callbacks: List[Callable[[StreamChunk], None]] = []

    def add_transform(
        self, transform: Callable[[StreamChunk], StreamChunk]
    ) -> None:
        self._transforms.append(transform)

    def add_filter(self, filter_fn: Callable[[StreamChunk], bool]) -> None:
        self._filters.append(filter_fn)

    def add_callback(self, callback: Callable[[StreamChunk], None]) -> None:
        self._callbacks.append(callback)

    def apply(self, chunk: StreamChunk) -> Optional[StreamChunk]:
        for filter_fn in self._filters:
            if not filter_fn(chunk):
                return None

        transformed = chunk
        for transform in self._transforms:
            transformed = transform(transformed)

        for callback in self._callbacks:
            try:
                callback(transformed)
            except Exception as e:
                logger.warning("Transform callback error: %s", str(e))

        return transformed


class StreamingHandler:
    """
    Process streaming responses from LLM providers.

    Handles chunk aggregation, SSE parsing, timeout management,
    partial response recovery, and stream transformation.
    """

    def __init__(
        self,
        stream: Optional[AsyncIterator[StreamChunk]] = None,
        timeout: float = 120.0,
        inactivity_timeout: float = 30.0,
        first_token_timeout: float = 30.0,
        buffer_size: int = 10000,
        provider: str = "unknown",
        model: str = "unknown",
    ):
        self.stream = stream
        self.provider = provider
        self.model = model
        self._state = StreamState.IDLE
        self._buffer = ChunkBuffer(max_size=buffer_size)
        self._timeout_manager = TimeoutManager(
            total_timeout=timeout,
            inactivity_timeout=inactivity_timeout,
            first_token_timeout=first_token_timeout,
        )
        self._transformer = StreamTransformer()
        self._chunk_count = 0
        self._cancel_event = asyncio.Event()
        self._error: Optional[Exception] = None
        self._callbacks: Dict[str, List[Callable]] = {
            "on_chunk": [],
            "on_complete": [],
            "on_error": [],
            "on_timeout": [],
        }
        logger.info(
            "StreamingHandler initialized: provider=%s, model=%s, timeout=%.1fs",
            provider,
            model,
            timeout,
        )

    @property
    def state(self) -> StreamState:
        return self._state

    @property
    def text(self) -> str:
        return self._buffer.get_text()

    @property
    def chunk_count(self) -> int:
        return self._chunk_count

    def on(self, event: str, callback: Callable) -> None:
        if event in self._callbacks:
            self._callbacks[event].append(callback)

    def add_transform(
        self, transform: Callable[[StreamChunk], StreamChunk]
    ) -> None:
        self._transformer.add_transform(transform)

    def add_filter(self, filter_fn: Callable[[StreamChunk], bool]) -> None:
        self._transformer.add_filter(filter_fn)

    async def process(self, chunk: StreamChunk) -> StreamChunk:
        transformed = self._transformer.apply(chunk)
        if transformed is None:
            return chunk

        self._buffer.add(transformed)
        self._chunk_count += 1
        self._timeout_manager.record_chunk()
        self._state = StreamState.STREAMING

        for callback in self._callbacks.get("on_chunk", []):
            try:
                callback(transformed)
            except Exception as e:
                logger.warning("on_chunk callback error: %s", str(e))

        return transformed

    async def aggregate(self) -> StreamResponse:
        start_time = time.time()
        self._state = StreamState.STREAMING
        self._timeout_manager.start()

        try:
            if self.stream is None:
                raise ValueError("No stream provided")

            async for raw_chunk in self.stream:
                if self._cancel_event.is_set():
                    self._state = StreamState.CANCELLED
                    logger.info("Stream cancelled by user")
                    break

                if self._timeout_manager.is_total_timeout():
                    self._state = StreamState.TIMED_OUT
                    logger.warning("Stream total timeout reached")
                    for callback in self._callbacks.get("on_timeout", []):
                        try:
                            callback()
                        except Exception:
                            pass
                    break

                if self._timeout_manager.is_inactivity_timeout():
                    self._state = StreamState.TIMED_OUT
                    logger.warning("Stream inactivity timeout reached")
                    break

                if self._timeout_manager.is_first_token_timeout():
                    self._state = StreamState.TIMED_OUT
                    logger.warning("First token timeout reached")
                    break

                chunk = await self.process(raw_chunk)

                if chunk.is_final:
                    self._state = StreamState.COMPLETED
                    break

        except asyncio.CancelledError:
            self._state = StreamState.CANCELLED
            logger.info("Stream cancelled")
        except Exception as e:
            self._state = StreamState.ERROR
            self._error = e
            logger.error("Stream error: %s", str(e))
            for callback in self._callbacks.get("on_error", []):
                try:
                    callback(e)
                except Exception:
                    pass

        latency_ms = (time.time() - start_time) * 1000
        ttft = self._timeout_manager.get_time_to_first_token()

        response = StreamResponse(
            text=self._buffer.get_text(),
            model=self.model,
            provider=self.provider,
            chunks=self._buffer.get_chunks(),
            usage=self._buffer.get_usage(),
            finish_reason=self._get_finish_reason(),
            latency_ms=latency_ms,
            total_chunks=self._chunk_count,
        )

        for callback in self._callbacks.get("on_complete", []):
            try:
                callback(response)
            except Exception as e:
                logger.warning("on_complete callback error: %s", str(e))

        logger.info(
            "Stream completed: provider=%s, model=%s, chunks=%d, latency=%.1fms, ttft=%s",
            self.provider,
            self.model,
            self._chunk_count,
            latency_ms,
            f"{ttft:.1f}ms" if ttft else "N/A",
        )

        return response

    async def process_raw_stream(
        self, raw_stream: AsyncIterator[str]
    ) -> StreamResponse:
        start_time = time.time()
        self._state = StreamState.STREAMING
        self._timeout_manager.start()

        try:
            async for raw_line in raw_stream:
                if self._cancel_event.is_set():
                    self._state = StreamState.CANCELLED
                    break

                if self._timeout_manager.is_total_timeout():
                    self._state = StreamState.TIMED_OUT
                    break

                event = SSEParser.parse_streaming_line(raw_line)
                if event is None:
                    continue

                if event.get("done"):
                    self._state = StreamState.COMPLETED
                    break

                data = event.get("data")
                if data:
                    chunk = self._parse_chunk_data(data)
                    if chunk:
                        await self.process(chunk)
                        if chunk.is_final:
                            self._state = StreamState.COMPLETED
                            break

        except asyncio.CancelledError:
            self._state = StreamState.CANCELLED
        except Exception as e:
            self._state = StreamState.ERROR
            self._error = e
            logger.error("Raw stream error: %s", str(e))

        latency_ms = (time.time() - start_time) * 1000

        return StreamResponse(
            text=self._buffer.get_text(),
            model=self.model,
            provider=self.provider,
            chunks=self._buffer.get_chunks(),
            usage=self._buffer.get_usage(),
            finish_reason=self._get_finish_reason(),
            latency_ms=latency_ms,
            total_chunks=self._chunk_count,
        )

    def _parse_chunk_data(self, data: Dict[str, Any]) -> Optional[StreamChunk]:
        try:
            choices = data.get("choices", [])
            if not choices:
                return None

            choice = choices[0]
            delta = choice.get("delta", {})
            text = delta.get("content", "") or delta.get("text", "")

            return StreamChunk(
                text=text,
                index=choice.get("index", self._chunk_count),
                finish_reason=choice.get("finish_reason"),
                usage=data.get("usage"),
                model=data.get("model", self.model),
                provider=self.provider,
                raw=json.dumps(data),
            )
        except (KeyError, IndexError) as e:
            logger.debug("Failed to parse chunk data: %s", str(e))
            return None

    def cancel(self) -> None:
        self._cancel_event.set()
        self._state = StreamState.CANCELLED
        logger.info("Stream cancel requested")

    def get_partial_text(self) -> str:
        return self._buffer.get_text()

    def get_partial_response(self) -> StreamResponse:
        return StreamResponse(
            text=self._buffer.get_text(),
            model=self.model,
            provider=self.provider,
            chunks=self._buffer.get_chunks(),
            usage=self._buffer.get_usage(),
            finish_reason="partial",
            latency_ms=self._timeout_manager.get_elapsed() * 1000,
            total_chunks=self._chunk_count,
        )

    def _get_finish_reason(self) -> str:
        last_chunk = self._buffer.get_last_chunk()
        if last_chunk and last_chunk.finish_reason:
            return last_chunk.finish_reason

        state_map = {
            StreamState.COMPLETED: "stop",
            StreamState.CANCELLED: "cancelled",
            StreamState.TIMED_OUT: "timeout",
            StreamState.ERROR: "error",
        }
        return state_map.get(self._state, "unknown")

    def reset(self) -> None:
        self._buffer.clear()
        self._timeout_manager.reset()
        self._chunk_count = 0
        self._cancel_event.clear()
        self._error = None
        self._state = StreamState.IDLE
        logger.debug("StreamingHandler reset")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "state": self._state.value,
            "chunk_count": self._chunk_count,
            "text_length": self._buffer.text_length,
            "elapsed_ms": self._timeout_manager.get_elapsed() * 1000,
            "ttft_ms": self._timeout_manager.get_time_to_first_token(),
            "error": str(self._error) if self._error else None,
        }


class StreamingAggregator:
    """Aggregate multiple streaming responses."""

    def __init__(self) -> None:
        self._handlers: List[StreamingHandler] = []
        self._results: List[StreamResponse] = []

    def add_handler(self, handler: StreamingHandler) -> None:
        self._handlers.append(handler)

    async def aggregate_all(self) -> List[StreamResponse]:
        tasks = [handler.aggregate() for handler in self._handlers]
        self._results = await asyncio.gather(*tasks, return_exceptions=True)
        successful = [
            r for r in self._results if isinstance(r, StreamResponse)
        ]
        logger.info(
            "Aggregated %d/%d streams",
            len(successful),
            len(self._handlers),
        )
        return successful

    def get_combined_text(self) -> str:
        return "\n".join(
            r.text for r in self._results if isinstance(r, StreamResponse)
        )

    def get_total_tokens(self) -> int:
        return sum(
            r.total_tokens
            for r in self._results
            if isinstance(r, StreamResponse)
        )

    def get_total_latency(self) -> float:
        return sum(
            r.latency_ms
            for r in self._results
            if isinstance(r, StreamResponse)
        )
