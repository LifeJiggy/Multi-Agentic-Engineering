"""SSE streaming support for the Multi-Agent Engineering System SDK.

Provides real-time Server-Sent Events streaming with automatic reconnection,
event filtering, heartbeat monitoring, and both synchronous and asynchronous
iteration patterns.

Synchronous example::

    from multi_agent.streaming import StreamManager, StreamFilter

    manager = StreamManager(
        url="http://localhost:8000/api/stream",
        api_key="sk-...",
    )
    manager.connect(execution_id="exec-abc")

    for event in manager:
        print(f"[{event.event_type}] {event.delta}")

    manager.disconnect()

Asynchronous example::

    import asyncio
    from multi_agent.streaming import AsyncStreamManager

    async def main():
        async with AsyncStreamManager(
            url="http://localhost:8000/api/stream",
            api_key="sk-...",
        ) as manager:
            await manager.connect(execution_id="exec-abc")
            async for event in manager:
                if event.delta:
                    print(event.delta, end="", flush=True)

    asyncio.run(main())
"""

from __future__ import annotations

import asyncio
import enum
import json
import logging
import time
from dataclasses import dataclass, field
from typing import (
    Any,
    AsyncIterator,
    Callable,
    Iterator,
    Sequence,
)

import httpx

logger = logging.getLogger("multi_agent.streaming")

__all__ = [
    "StreamEvent",
    "StreamChunk",
    "StreamManager",
    "AsyncStreamManager",
    "StreamFilter",
    "StreamBuffer",
    "ReconnectionPolicy",
    "StreamCallbacks",
    "StreamError",
    "StreamConnectionError",
    "StreamTimeoutError",
    "StreamBufferOverflowError",
]


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class StreamEvent(str, enum.Enum):
    """Type of event received on the SSE stream."""

    TEXT_DELTA = "text_delta"
    TOOL_CALL_START = "tool_call_start"
    TOOL_CALL_DELTA = "tool_call_delta"
    TOOL_CALL_END = "tool_call_end"
    EXECUTION_COMPLETE = "execution_complete"
    EXECUTION_ERROR = "execution_error"
    HEARTBEAT = "heartbeat"
    RECONNECT = "reconnect"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class StreamError(Exception):
    """Base exception for all streaming errors."""

    def __init__(self, message: str, *, event_id: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.event_id = event_id


class StreamConnectionError(StreamError):
    """Raised when the SSE connection cannot be established."""


class StreamTimeoutError(StreamError):
    """Raised when a read or heartbeat timeout occurs."""


class StreamBufferOverflowError(StreamError):
    """Raised when the internal event buffer exceeds its maximum size."""


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class StreamChunk:
    """A single event from the SSE stream.

    Attributes:
        event_type: The kind of event (text delta, tool call, etc.).
        execution_id: ID of the execution this chunk belongs to.
        delta: Incremental text content, if any.
        tool_call_id: ID of the tool call, for tool-related events.
        tool_name: Name of the tool being called.
        tool_args: Arguments passed to the tool (on TOOL_CALL_START).
        tool_result: Result returned by the tool (on TOOL_CALL_END).
        finished: Whether the stream is complete.
        error: Error message if the stream ended abnormally.
        metadata: Arbitrary key-value metadata from the server.
        timestamp: Server-side timestamp of the event (epoch seconds).
        event_id: SSE event ID for reconnection.
        retry_ms: Server-requested retry interval in milliseconds.
    """

    event_type: StreamEvent = StreamEvent.TEXT_DELTA
    execution_id: str = ""
    delta: str | None = None
    tool_call_id: str | None = None
    tool_name: str | None = None
    tool_args: dict[str, Any] | None = None
    tool_result: Any | None = None
    finished: bool = False
    error: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: float = 0.0
    event_id: str | None = None
    retry_ms: int | None = None

    @classmethod
    def from_sse(cls, raw: _RawSSEEvent) -> StreamChunk:
        """Parse a raw SSE event into a StreamChunk."""
        data: dict[str, Any] = {}
        if raw.data:
            try:
                data = json.loads(raw.data)
            except json.JSONDecodeError:
                data = {"delta": raw.data}

        event_type_str = raw.event or data.get("event_type", "text_delta")
        try:
            event_type = StreamEvent(event_type_str)
        except ValueError:
            event_type = StreamEvent.TEXT_DELTA

        return cls(
            event_type=event_type,
            execution_id=data.get("execution_id", ""),
            delta=data.get("delta"),
            tool_call_id=data.get("tool_call_id"),
            tool_name=data.get("tool_name"),
            tool_args=data.get("tool_args"),
            tool_result=data.get("tool_result"),
            finished=data.get("finished", event_type in (StreamEvent.EXECUTION_COMPLETE, StreamEvent.EXECUTION_ERROR)),
            error=data.get("error"),
            metadata=data.get("metadata", {}),
            timestamp=data.get("timestamp", time.time()),
            event_id=raw.id,
            retry_ms=raw.retry,
        )


@dataclass
class _RawSSEEvent:
    """Internal representation of a parsed SSE frame."""

    event: str | None = None
    data: str | None = None
    id: str | None = None
    retry: int | None = None


# ---------------------------------------------------------------------------
# Callbacks
# ---------------------------------------------------------------------------

@dataclass
class StreamCallbacks:
    """User-supplied event handlers for stream events.

    All callbacks are optional. Each receives the ``StreamChunk`` that
    triggered it.
    """

    on_text_delta: Callable[[StreamChunk], None] | None = None
    on_tool_call_start: Callable[[StreamChunk], None] | None = None
    on_tool_call_delta: Callable[[StreamChunk], None] | None = None
    on_tool_call_end: Callable[[StreamChunk], None] | None = None
    on_complete: Callable[[StreamChunk], None] | None = None
    on_error: Callable[[StreamChunk], None] | None = None
    on_heartbeat: Callable[[StreamChunk], None] | None = None
    on_reconnect: Callable[[StreamChunk], None] | None = None

    def dispatch(self, chunk: StreamChunk) -> None:
        """Route a chunk to the appropriate callback."""
        dispatch_table: dict[StreamEvent, Callable[[StreamChunk], None] | None] = {
            StreamEvent.TEXT_DELTA: self.on_text_delta,
            StreamEvent.TOOL_CALL_START: self.on_tool_call_start,
            StreamEvent.TOOL_CALL_DELTA: self.on_tool_call_delta,
            StreamEvent.TOOL_CALL_END: self.on_tool_call_end,
            StreamEvent.EXECUTION_COMPLETE: self.on_complete,
            StreamEvent.EXECUTION_ERROR: self.on_error,
            StreamEvent.HEARTBEAT: self.on_heartbeat,
            StreamEvent.RECONNECT: self.on_reconnect,
        }
        handler = dispatch_table.get(chunk.event_type)
        if handler is not None:
            handler(chunk)


# ---------------------------------------------------------------------------
# Reconnection policy
# ---------------------------------------------------------------------------

@dataclass
class ReconnectionPolicy:
    """Controls automatic reconnection behavior.

    Attributes:
        max_attempts: Maximum reconnection attempts before giving up.
            Use ``0`` to disable automatic reconnection.
        base_delay: Initial delay in seconds before the first retry.
        max_delay: Upper bound for the exponential backoff delay.
        jitter: Random jitter factor (0.0–1.0) added to each delay.
        backoff_factor: Multiplier applied to the delay after each failure.
    """

    max_attempts: int = 5
    base_delay: float = 1.0
    max_delay: float = 30.0
    jitter: float = 0.25
    backoff_factor: float = 2.0

    def delay_for_attempt(self, attempt: int) -> float:
        """Compute the wait time in seconds for a given attempt number.

        Args:
            attempt: 1-indexed attempt number.

        Returns:
            Delay in seconds, capped at ``max_delay``.
        """
        import random

        delay = self.base_delay * (self.backoff_factor ** (attempt - 1))
        delay = min(delay, self.max_delay)
        if self.jitter > 0:
            jitter_range = delay * self.jitter
            delay += random.uniform(-jitter_range, jitter_range)
        return max(0.0, delay)


# ---------------------------------------------------------------------------
# Stream filter
# ---------------------------------------------------------------------------

@dataclass
class StreamFilter:
    """Filter which events are yielded to the consumer.

    Attributes:
        event_types: If set, only these event types are yielded.
        execution_ids: If set, only events for these execution IDs are yielded.
        exclude_heartbeats: If ``True``, heartbeat events are silently dropped.
    """

    event_types: set[StreamEvent] | None = None
    execution_ids: set[str] | None = None
    exclude_heartbeats: bool = True

    def matches(self, chunk: StreamChunk) -> bool:
        """Return ``True`` if the chunk passes this filter."""
        if self.exclude_heartbeats and chunk.event_type == StreamEvent.HEARTBEAT:
            return False
        if self.event_types is not None and chunk.event_type not in self.event_types:
            return False
        if self.execution_ids is not None and chunk.execution_id not in self.execution_ids:
            return False
        return True


# ---------------------------------------------------------------------------
# Stream buffer
# ---------------------------------------------------------------------------

class StreamBuffer:
    """Bounded ring buffer for SSE events.

    Useful when the consumer cannot keep up with the stream and events
    need to be temporarily queued.

    Args:
        max_size: Maximum number of events the buffer can hold.
            Use ``0`` for an unbounded buffer (not recommended).
    """

    def __init__(self, max_size: int = 1024) -> None:
        self._max_size = max_size
        self._buffer: list[StreamChunk] = []
        self._consumers: list[asyncio.Event] = []

    @property
    def size(self) -> int:
        """Number of events currently buffered."""
        return len(self._buffer)

    @property
    def is_full(self) -> bool:
        """Whether the buffer has reached capacity."""
        return self._max_size > 0 and len(self._buffer) >= self._max_size

    def put(self, chunk: StreamChunk) -> None:
        """Add an event to the buffer.

        Raises:
            StreamBufferOverflowError: If the buffer is full.
        """
        if self.is_full:
            raise StreamBufferOverflowError(
                f"Stream buffer overflow: {len(self._buffer)}/{self._max_size} events"
            )
        self._buffer.append(chunk)
        for evt in self._consumers:
            evt.set()

    def get_nowait(self) -> StreamChunk | None:
        """Remove and return the oldest event, or ``None`` if empty."""
        if not self._buffer:
            return None
        return self._buffer.pop(0)

    async def wait_for_event(self, timeout: float = 30.0) -> StreamChunk | None:
        """Block until an event is available or timeout expires.

        Args:
            timeout: Maximum seconds to wait.

        Returns:
            The next event, or ``None`` on timeout.
        """
        if self._buffer:
            return self._buffer.pop(0)

        ready = asyncio.Event()
        self._consumers.append(ready)
        try:
            try:
                await asyncio.wait_for(ready.wait(), timeout=timeout)
            except asyncio.TimeoutError:
                return None
            return self._buffer.pop(0) if self._buffer else None
        finally:
            self._consumers.remove(ready)

    def clear(self) -> None:
        """Discard all buffered events."""
        self._buffer.clear()

    def drain(self, max_items: int | None = None) -> list[StreamChunk]:
        """Remove and return up to *max_items* events (or all if ``None``)."""
        if max_items is None:
            items = list(self._buffer)
            self._buffer.clear()
            return items
        items = self._buffer[:max_items]
        self._buffer = self._buffer[max_items:]
        return items


# ---------------------------------------------------------------------------
# SSE line parser
# ---------------------------------------------------------------------------

def _parse_sse_lines(lines: Sequence[str]) -> list[_RawSSEEvent]:
    """Parse a sequence of raw SSE text lines into structured events.

    SSE format:
        - ``data: <payload>`` — event payload
        - ``event: <name>`` — event type name
        - ``id: <id>`` — last event ID for reconnection
        - ``retry: <ms>`` — recommended reconnection interval
        - Empty line — end of current event
    """
    events: list[_RawSSEEvent] = []
    current = _RawSSEEvent()

    for line in lines:
        if line == "":
            if current.data is not None or current.event is not None:
                events.append(current)
            current = _RawSSEEvent()
            continue

        if line.startswith(":"):
            continue

        if line.startswith("data:"):
            payload = line[5:].lstrip()
            if current.data is None:
                current.data = payload
            else:
                current.data += "\n" + payload
        elif line.startswith("event:"):
            current.event = line[6:].lstrip()
        elif line.startswith("id:"):
            current.id = line[3:].lstrip()
        elif line.startswith("retry:"):
            try:
                current.retry = int(line[6:].lstrip())
            except ValueError:
                pass

    if current.data is not None or current.event is not None:
        events.append(current)

    return events


# ---------------------------------------------------------------------------
# Synchronous StreamManager
# ---------------------------------------------------------------------------

class StreamManager:
    """Synchronous SSE stream manager with reconnection and filtering.

    Args:
        url: SSE endpoint URL.
        api_key: Optional API key for ``Authorization: Bearer`` header.
        timeout: Read timeout in seconds.
        policy: Reconnection policy, or ``None`` for defaults.
        event_filter: Optional filter applied before yielding events.
        callbacks: Optional event handlers.

    Example::

        manager = StreamManager(
            url="http://localhost:8000/api/stream",
            api_key="sk-...",
        )
        manager.connect(execution_id="exec-abc")

        for chunk in manager:
            if chunk.event_type == StreamEvent.TEXT_DELTA:
                print(chunk.delta, end="")

        manager.disconnect()
    """

    def __init__(
        self,
        url: str,
        *,
        api_key: str | None = None,
        timeout: float = 60.0,
        policy: ReconnectionPolicy | None = None,
        event_filter: StreamFilter | None = None,
        callbacks: StreamCallbacks | None = None,
    ) -> None:
        self.url = url
        self.api_key = api_key
        self.timeout = timeout
        self.policy = policy or ReconnectionPolicy()
        self.event_filter = event_filter or StreamFilter()
        self.callbacks = callbacks or StreamCallbacks()
        self._client: httpx.Client | None = None
        self._connected = False
        self._last_event_id: str | None = None
        self._attempt = 0
        self._buffer: StreamBuffer = StreamBuffer(max_size=4096)
        self._iterator_exhausted = False

    def connect(self, execution_id: str | None = None, **params: str) -> None:
        """Open the SSE connection.

        Args:
            execution_id: Optional execution ID to subscribe to.
            **params: Additional query parameters.

        Raises:
            StreamConnectionError: If the connection cannot be established.
        """
        self._attempt = 0
        self._do_connect(execution_id=execution_id, params=params)

    def _do_connect(
        self,
        execution_id: str | None = None,
        params: dict[str, str] | None = None,
    ) -> None:
        query: dict[str, str] = dict(params or {})
        if execution_id:
            query["execution_id"] = execution_id
        if self._last_event_id:
            query["last_event_id"] = self._last_event_id

        headers: dict[str, str] = {"Accept": "text/event-stream", "Cache-Control": "no-cache"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            self._client = httpx.Client(timeout=self.timeout)
            self._client.__enter__()
            response = self._client.get(
                self.url,
                params=query,
                headers=headers,
            )
            if response.status_code >= 400:
                raise StreamConnectionError(
                    f"SSE connection failed with HTTP {response.status_code}"
                )
            self._connected = True
            self._attempt = 0
            logger.info("SSE connected to %s", self.url)
        except httpx.RequestError as exc:
            raise StreamConnectionError(f"SSE connection failed: {exc}") from exc

    def disconnect(self) -> None:
        """Close the SSE connection and release resources."""
        self._connected = False
        if self._client is not None:
            try:
                self._client.__exit__(None, None, None)
            except Exception:
                pass
            self._client = None
        logger.info("SSE disconnected")

    def _reconnect(self) -> bool:
        """Attempt to reconnect using the configured policy.

        Returns:
            ``True`` if reconnection succeeded, ``False`` otherwise.
        """
        if self.policy.max_attempts <= 0:
            return False
        while self._attempt < self.policy.max_attempts:
            self._attempt += 1
            delay = self.policy.delay_for_attempt(self._attempt)
            logger.warning(
                "Reconnecting in %.1fs (attempt %d/%d)",
                delay, self._attempt, self.policy.max_attempts,
            )
            time.sleep(delay)
            try:
                self._do_connect()
                return True
            except StreamConnectionError:
                continue
        return False

    def _read_events(self) -> list[StreamChunk]:
        """Read and parse available SSE data from the connection."""
        if self._client is None:
            return []
        try:
            response = self._client.get(
                self.url,
                headers={"Accept": "text/event-stream", "Cache-Control": "no-cache"},
                timeout=self.timeout,
            )
            lines = response.text.splitlines()
        except httpx.RequestError:
            return []

        raw_events = _parse_sse_lines(lines)
        chunks: list[StreamChunk] = []
        for raw in raw_events:
            chunk = StreamChunk.from_sse(raw)
            if chunk.event_id:
                self._last_event_id = chunk.event_id
            if chunk.retry_ms is not None:
                self.policy.base_delay = max(0.5, chunk.retry_ms / 1000.0)
            chunks.append(chunk)
        return chunks

    def __iter__(self) -> Iterator[StreamChunk]:
        """Iterate over SSE events, reconnecting on failure."""
        while True:
            if not self._connected:
                if not self._reconnect():
                    break
            try:
                chunks = self._read_events()
                if not chunks:
                    if self._connected and not self._reconnect():
                        break
                    continue
                for chunk in chunks:
                    self.callbacks.dispatch(chunk)
                    if self.event_filter.matches(chunk):
                        yield chunk
                    if chunk.finished:
                        self._iterator_exhausted = True
                        return
            except Exception as exc:
                logger.error("Stream read error: %s", exc)
                if not self._reconnect():
                    break
        self.disconnect()

    def __enter__(self) -> StreamManager:
        return self

    def __exit__(self, *args: Any) -> None:
        self.disconnect()


# ---------------------------------------------------------------------------
# Async StreamManager
# ---------------------------------------------------------------------------

class AsyncStreamManager:
    """Asynchronous SSE stream manager with reconnection and filtering.

    Supports ``async for`` iteration and async context manager protocol.

    Args:
        url: SSE endpoint URL.
        api_key: Optional API key for ``Authorization: Bearer`` header.
        timeout: Read timeout in seconds.
        policy: Reconnection policy, or ``None`` for defaults.
        event_filter: Optional filter applied before yielding events.
        callbacks: Optional event handlers.

    Example::

        async with AsyncStreamManager(
            url="http://localhost:8000/api/stream",
            api_key="sk-...",
        ) as manager:
            await manager.connect(execution_id="exec-abc")
            async for chunk in manager:
                if chunk.delta:
                    print(chunk.delta, end="", flush=True)
    """

    def __init__(
        self,
        url: str,
        *,
        api_key: str | None = None,
        timeout: float = 60.0,
        policy: ReconnectionPolicy | None = None,
        event_filter: StreamFilter | None = None,
        callbacks: StreamCallbacks | None = None,
    ) -> None:
        self.url = url
        self.api_key = api_key
        self.timeout = timeout
        self.policy = policy or ReconnectionPolicy()
        self.event_filter = event_filter or StreamFilter()
        self.callbacks = callbacks or StreamCallbacks()
        self._client: httpx.AsyncClient | None = None
        self._connected = False
        self._last_event_id: str | None = None
        self._attempt = 0
        self._buffer: StreamBuffer = StreamBuffer(max_size=4096)

    async def connect(self, execution_id: str | None = None, **params: str) -> None:
        """Open the SSE connection asynchronously.

        Args:
            execution_id: Optional execution ID to subscribe to.
            **params: Additional query parameters.

        Raises:
            StreamConnectionError: If the connection cannot be established.
        """
        self._attempt = 0
        await self._do_connect(execution_id=execution_id, params=params)

    async def _do_connect(
        self,
        execution_id: str | None = None,
        params: dict[str, str] | None = None,
    ) -> None:
        query: dict[str, str] = dict(params or {})
        if execution_id:
            query["execution_id"] = execution_id
        if self._last_event_id:
            query["last_event_id"] = self._last_event_id

        headers: dict[str, str] = {"Accept": "text/event-stream", "Cache-Control": "no-cache"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            self._client = httpx.AsyncClient(timeout=self.timeout)
            response = await self._client.get(
                self.url,
                params=query,
                headers=headers,
            )
            if response.status_code >= 400:
                raise StreamConnectionError(
                    f"SSE connection failed with HTTP {response.status_code}"
                )
            self._connected = True
            self._attempt = 0
            logger.info("SSE connected to %s", self.url)
        except httpx.RequestError as exc:
            raise StreamConnectionError(f"SSE connection failed: {exc}") from exc

    async def disconnect(self) -> None:
        """Close the SSE connection and release resources."""
        self._connected = False
        if self._client is not None:
            try:
                await self._client.aclose()
            except Exception:
                pass
            self._client = None
        logger.info("SSE disconnected")

    async def _reconnect(self) -> bool:
        """Attempt to reconnect using the configured policy.

        Returns:
            ``True`` if reconnection succeeded, ``False`` otherwise.
        """
        if self.policy.max_attempts <= 0:
            return False
        while self._attempt < self.policy.max_attempts:
            self._attempt += 1
            delay = self.policy.delay_for_attempt(self._attempt)
            logger.warning(
                "Reconnecting in %.1fs (attempt %d/%d)",
                delay, self._attempt, self.policy.max_attempts,
            )
            await asyncio.sleep(delay)
            try:
                await self._do_connect()
                return True
            except StreamConnectionError:
                continue
        return False

    async def __aiter__(self) -> AsyncIterator[StreamChunk]:
        """Iterate over SSE events asynchronously, reconnecting on failure."""
        while True:
            if not self._connected:
                if not await self._reconnect():
                    break
            try:
                chunks = await self._read_events()
                if not chunks:
                    if self._connected and not await self._reconnect():
                        break
                    continue
                for chunk in chunks:
                    self.callbacks.dispatch(chunk)
                    if self.event_filter.matches(chunk):
                        yield chunk
                    if chunk.finished:
                        return
            except Exception as exc:
                logger.error("Stream read error: %s", exc)
                if not await self._reconnect():
                    break
        await self.disconnect()

    async def _read_events(self) -> list[StreamChunk]:
        """Read and parse available SSE data from the connection."""
        if self._client is None:
            return []
        try:
            response = await self._client.get(
                self.url,
                headers={"Accept": "text/event-stream", "Cache-Control": "no-cache"},
            )
            lines = response.text.splitlines()
        except httpx.RequestError:
            return []

        raw_events = _parse_sse_lines(lines)
        chunks: list[StreamChunk] = []
        for raw in raw_events:
            chunk = StreamChunk.from_sse(raw)
            if chunk.event_id:
                self._last_event_id = chunk.event_id
            if chunk.retry_ms is not None:
                self.policy.base_delay = max(0.5, chunk.retry_ms / 1000.0)
            chunks.append(chunk)
        return chunks

    async def __aenter__(self) -> AsyncStreamManager:
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.disconnect()
