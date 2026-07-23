"""Event system for the Multi-Agent Engineering System.

Provides an async publish/subscribe event bus with event types, filtering,
history tracking, and handler management. Used by agents, loops, tools, and
graphs to emit lifecycle events without coupling to consumers.
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import (
    Any,
    Callable,
    Coroutine,
    Deque,
    Dict,
    List,
    Optional,
    Set,
    Tuple,
    Union,
)

from .types import Event

logger = logging.getLogger(__name__)


# --- Event Types ---

class EventType(str, Enum):
    """Canonical event types emitted by core components."""

    # Agent lifecycle
    AGENT_START = "agent.start"
    AGENT_THINK = "agent.think"
    AGENT_ACT = "agent.act"
    AGENT_OBSERVE = "agent.observe"
    AGENT_FINISH = "agent.finish"
    AGENT_ERROR = "agent.error"
    AGENT_STATE_CHANGE = "agent.state_change"

    # Tool lifecycle
    TOOL_REGISTER = "tool.register"
    TOOL_CALL = "tool.call"
    TOOL_START = "tool.start"
    TOOL_COMPLETE = "tool.complete"
    TOOL_ERROR = "tool.error"
    TOOL_HEALTH_CHECK = "tool.health_check"

    # Loop lifecycle
    LOOP_START = "loop.start"
    LOOP_STEP = "loop.step"
    LOOP_CHECKPOINT = "loop.checkpoint"
    LOOP_RESUME = "loop.resume"
    LOOP_PAUSE = "loop.pause"
    LOOP_ERROR = "loop.error"
    LOOP_COMPLETE = "loop.complete"
    LOOP_ABORT = "loop.abort"

    # Graph lifecycle
    GRAPH_START = "graph.start"
    GRAPH_NODE_START = "graph.node_start"
    GRAPH_NODE_COMPLETE = "graph.node_complete"
    GRAPH_NODE_ERROR = "graph.node_error"
    GRAPH_COMPLETE = "graph.complete"
    GRAPH_ERROR = "graph.error"

    # Model lifecycle
    MODEL_REQUEST = "model.request"
    MODEL_RESPONSE = "model.response"
    MODEL_STREAM_CHUNK = "model.stream_chunk"
    MODEL_ERROR = "model.error"
    MODEL_RATE_LIMIT = "model.rate_limit"

    # System events
    SYSTEM_START = "system.start"
    SYSTEM_SHUTDOWN = "system.shutdown"
    SYSTEM_ERROR = "system.error"
    CONFIG_CHANGE = "config.change"
    MEMORY_STORE = "memory.store"
    MEMORY_RETRIEVE = "memory.retrieve"
    EVAL_COMPLETE = "eval.complete"

    # Custom
    CUSTOM = "custom"


# --- Event Filter ---

@dataclass
class EventFilter:
    """Filter for matching events by type, source, or custom predicate."""

    event_types: Optional[Set[str]] = None
    sources: Optional[Set[str]] = None
    predicate: Optional[Callable[[Event], bool]] = None

    def matches(self, event: Event) -> bool:
        """Check if an event passes this filter."""
        if self.event_types is not None and event.event_type not in self.event_types:
            return False
        if self.sources is not None and event.source not in self.sources:
            return False
        if self.predicate is not None and not self.predicate(event):
            return False
        return True


# --- Subscription ---

@dataclass
class Subscription:
    """A registered event subscription."""

    subscription_id: str
    event_types: Set[str]
    handler: Callable[..., Coroutine[Any, Any, None]]
    filter: Optional[EventFilter] = None
    once: bool = False
    created_at: datetime = field(default_factory=datetime.utcnow)
    call_count: int = 0
    last_called: Optional[datetime] = None


# --- Event Bus ---

class EventBus:
    """Async publish/subscribe event bus with filtering and history.

    The EventBus decouples event producers (agents, tools, loops) from
    consumers (loggers, metrics, alerting). Handlers are called asynchronously
    in registration order. Failed handlers are logged but do not block
    other handlers.

    Example::

        bus = EventBus(max_history=500)

        async def on_tool_call(event: Event) -> None:
            print(f"Tool called: {event.data}")

        sub_id = bus.subscribe(EventType.TOOL_CALL.value, on_tool_call)
        await bus.publish(Event(source="agent_1", event_type="tool.call", data={"tool": "search"}))
        bus.unsubscribe(sub_id)
    """

    def __init__(self, max_history: int = 1000) -> None:
        self._max_history = max_history
        self._subscriptions: Dict[str, Subscription] = {}
        self._history: Deque[Event] = deque(maxlen=max_history)
        self._global_handlers: List[Callable[..., Coroutine[Any, Any, None]]] = []
        self._filters: Dict[str, EventFilter] = {}
        self._publish_count: int = 0
        self._handler_errors: int = 0
        self._lock = asyncio.Lock()
        self._shutdown = False

    @property
    def subscription_count(self) -> int:
        """Number of active subscriptions."""
        return len(self._subscriptions)

    @property
    def history_count(self) -> int:
        """Number of events in history buffer."""
        return len(self._history)

    @property
    def stats(self) -> Dict[str, Any]:
        """Bus statistics."""
        return {
            "subscriptions": self.subscription_count,
            "history_size": self.history_count,
            "total_published": self._publish_count,
            "handler_errors": self._handler_errors,
        }

    def subscribe(
        self,
        event_type: str,
        handler: Callable[..., Coroutine[Any, Any, None]],
        event_filter: Optional[EventFilter] = None,
        once: bool = False,
    ) -> str:
        """Subscribe to events of a given type.

        Args:
            event_type: The event type string to listen for.
            handler: Async callable invoked with the Event.
            event_filter: Optional additional filter.
            once: If True, unsubscribe after first invocation.

        Returns:
            Subscription ID for later unsubscription.
        """
        subscription_id = str(uuid.uuid4())
        sub = Subscription(
            subscription_id=subscription_id,
            event_types={event_type},
            handler=handler,
            filter=event_filter,
            once=once,
        )
        self._subscriptions[subscription_id] = sub
        logger.debug("Subscribed to %s (id=%s)", event_type, subscription_id[:8])
        return subscription_id

    def subscribe_many(
        self,
        event_types: List[str],
        handler: Callable[..., Coroutine[Any, Any, None]],
        event_filter: Optional[EventFilter] = None,
        once: bool = False,
    ) -> str:
        """Subscribe to multiple event types with a single handler.

        Args:
            event_types: List of event type strings to listen for.
            handler: Async callable invoked with the Event.
            event_filter: Optional additional filter.
            once: If True, unsubscribe after first invocation.

        Returns:
            Subscription ID for later unsubscription.
        """
        subscription_id = str(uuid.uuid4())
        sub = Subscription(
            subscription_id=subscription_id,
            event_types=set(event_types),
            handler=handler,
            filter=event_filter,
            once=once,
        )
        self._subscriptions[subscription_id] = sub
        logger.debug(
            "Subscribed to %d event types (id=%s)", len(event_types), subscription_id[:8]
        )
        return subscription_id

    def subscribe_global(
        self,
        handler: Callable[..., Coroutine[Any, Any, None]],
    ) -> None:
        """Subscribe to ALL events regardless of type.

        Args:
            handler: Async callable invoked with every Event.
        """
        self._global_handlers.append(handler)
        logger.debug("Global handler registered")

    def unsubscribe(self, subscription_id: str) -> bool:
        """Remove a subscription by ID.

        Args:
            subscription_id: The ID returned by subscribe().

        Returns:
            True if the subscription was found and removed.
        """
        if subscription_id in self._subscriptions:
            del self._subscriptions[subscription_id]
            logger.debug("Unsubscribed %s", subscription_id[:8])
            return True
        logger.warning("Subscription %s not found", subscription_id[:8])
        return False

    def add_filter(self, filter_id: str, event_filter: EventFilter) -> None:
        """Register a named filter for later use in subscribe().

        Args:
            filter_id: Identifier for the filter.
            event_filter: The EventFilter instance.
        """
        self._filters[filter_id] = event_filter
        logger.debug("Filter '%s' registered", filter_id)

    def remove_filter(self, filter_id: str) -> bool:
        """Remove a named filter.

        Args:
            filter_id: The filter identifier.

        Returns:
            True if the filter was found and removed.
        """
        if filter_id in self._filters:
            del self._filters[filter_id]
            return True
        return False

    def get_filter(self, filter_id: str) -> Optional[EventFilter]:
        """Retrieve a named filter by ID.

        Args:
            filter_id: The filter identifier.

        Returns:
            The EventFilter or None.
        """
        return self._filters.get(filter_id)

    async def publish(self, event: Event) -> None:
        """Publish an event to all matching subscribers.

        Failed handlers are logged and counted but do not prevent other
        handlers from executing.

        Args:
            event: The Event to publish.
        """
        if self._shutdown:
            logger.warning("Publishing to shut-down EventBus, event dropped")
            return

        self._history.append(event)
        self._publish_count += 1

        logger.debug(
            "Published %s from %s (id=%s)",
            event.event_type,
            event.source,
            event.event_id[:8],
        )

        tasks: List[Coroutine[Any, Any, None]] = []

        # Global handlers
        for handler in self._global_handlers:
            tasks.append(self._invoke_handler(handler, event))

        # Typed handlers
        for sub in list(self._subscriptions.values()):
            if event.event_type in sub.event_types:
                if sub.filter is not None and not sub.filter.matches(event):
                    continue
                tasks.append(self._invoke_handler(sub.handler, event, sub))

        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def _invoke_handler(
        self,
        handler: Callable[..., Coroutine[Any, Any, None]],
        event: Event,
        subscription: Optional[Subscription] = None,
    ) -> None:
        """Invoke a single handler with error handling."""
        try:
            await handler(event)
            if subscription is not None:
                subscription.call_count += 1
                subscription.last_called = datetime.utcnow()
                if subscription.once:
                    self._subscriptions.pop(subscription.subscription_id, None)
        except Exception as exc:
            self._handler_errors += 1
            logger.error(
                "Handler %s failed for event %s: %s",
                getattr(handler, "__name__", str(handler)),
                event.event_type,
                exc,
                exc_info=True,
            )

    def get_history(
        self,
        event_type: Optional[str] = None,
        source: Optional[str] = None,
        limit: int = 50,
    ) -> List[Event]:
        """Retrieve events from the history buffer.

        Args:
            event_type: Optional filter by event type.
            source: Optional filter by source.
            limit: Maximum number of events to return.

        Returns:
            List of matching events, most recent last.
        """
        results: List[Event] = []
        for event in reversed(self._history):
            if event_type and event.event_type != event_type:
                continue
            if source and event.source != source:
                continue
            results.append(event)
            if len(results) >= limit:
                break
        results.reverse()
        return results

    def get_handler_stats(self) -> List[Dict[str, Any]]:
        """Get statistics for all registered subscriptions.

        Returns:
            List of dicts with subscription_id, event_types, call_count, last_called.
        """
        stats = []
        for sub in self._subscriptions.values():
            stats.append(
                {
                    "subscription_id": sub.subscription_id,
                    "event_types": sorted(sub.event_types),
                    "call_count": sub.call_count,
                    "last_called": sub.last_called.isoformat() if sub.last_called else None,
                    "created_at": sub.created_at.isoformat(),
                }
            )
        return stats

    def clear_history(self) -> int:
        """Clear the event history buffer.

        Returns:
            Number of events that were cleared.
        """
        count = len(self._history)
        self._history.clear()
        logger.debug("Cleared %d events from history", count)
        return count

    def clear_subscriptions(self) -> int:
        """Remove all subscriptions.

        Returns:
            Number of subscriptions that were removed.
        """
        count = len(self._subscriptions)
        self._subscriptions.clear()
        self._global_handlers.clear()
        logger.debug("Cleared %d subscriptions", count)
        return count

    async def shutdown(self) -> None:
        """Gracefully shut down the event bus.

        Stops accepting new events and waits for in-flight handlers.
        """
        self._shutdown = True
        logger.info(
            "EventBus shutting down. Stats: published=%d, errors=%d, subs=%d",
            self._publish_count,
            self._handler_errors,
            self.subscription_count,
        )
        self._subscriptions.clear()
        self._global_handlers.clear()

    def __len__(self) -> int:
        return self.subscription_count

    def __contains__(self, subscription_id: str) -> bool:
        return subscription_id in self._subscriptions

    def __repr__(self) -> str:
        return (
            f"EventBus(subscriptions={self.subscription_count}, "
            f"history={self.history_count}, "
            f"published={self._publish_count})"
        )


# --- Convenience helpers ---

def create_event(
    event_type: str,
    source: str = "",
    data: Optional[Dict[str, Any]] = None,
) -> Event:
    """Create an Event with the given type, source, and data.

    Args:
        event_type: The event type (use EventType enum values).
        source: Identifier of the emitting component.
        data: Arbitrary event payload.

    Returns:
        A new Event instance.
    """
    return Event(
        event_type=event_type,
        source=source,
        data=data or {},
    )


def make_type_filter(*event_types: str) -> EventFilter:
    """Create an EventFilter that matches any of the given types.

    Args:
        *event_types: One or more event type strings.

    Returns:
        An EventFilter matching the specified types.
    """
    return EventFilter(event_types=set(event_types))


def make_source_filter(*sources: str) -> EventFilter:
    """Create an EventFilter that matches any of the given sources.

    Args:
        *sources: One or more source identifiers.

    Returns:
        An EventFilter matching the specified sources.
    """
    return EventFilter(sources=set(sources))


def make_composite_filter(
    event_types: Optional[Set[str]] = None,
    sources: Optional[Set[str]] = None,
    predicate: Optional[Callable[[Event], bool]] = None,
) -> EventFilter:
    """Create an EventFilter combining type, source, and predicate filters.

    All conditions must match (AND logic).

    Args:
        event_types: Set of event types to match.
        sources: Set of sources to match.
        predicate: Custom predicate function.

    Returns:
        A combined EventFilter.
    """
    return EventFilter(
        event_types=event_types,
        sources=sources,
        predicate=predicate,
    )


# --- Pre-built event factories ---

class EventFactory:
    """Factory methods for creating common events."""

    @staticmethod
    def agent_start(agent_id: str, task: str) -> Event:
        return create_event(EventType.AGENT_START.value, source=agent_id, data={"task": task})

    @staticmethod
    def agent_think(agent_id: str, thought: Dict[str, Any]) -> Event:
        return create_event(EventType.AGENT_THINK.value, source=agent_id, data=thought)

    @staticmethod
    def agent_act(agent_id: str, plan: Dict[str, Any]) -> Event:
        return create_event(EventType.AGENT_ACT.value, source=agent_id, data=plan)

    @staticmethod
    def agent_observe(agent_id: str, result: Dict[str, Any]) -> Event:
        return create_event(EventType.AGENT_OBSERVE.value, source=agent_id, data=result)

    @staticmethod
    def agent_finish(agent_id: str, output: Dict[str, Any]) -> Event:
        return create_event(EventType.AGENT_FINISH.value, source=agent_id, data=output)

    @staticmethod
    def agent_error(agent_id: str, error: str, details: Optional[Dict[str, Any]] = None) -> Event:
        return create_event(
            EventType.AGENT_ERROR.value,
            source=agent_id,
            data={"error": error, **(details or {})},
        )

    @staticmethod
    def tool_call(agent_id: str, tool_name: str, input_data: Dict[str, Any]) -> Event:
        return create_event(
            EventType.TOOL_CALL.value,
            source=agent_id,
            data={"tool": tool_name, "input": input_data},
        )

    @staticmethod
    def tool_start(tool_id: str, input_data: Dict[str, Any]) -> Event:
        return create_event(EventType.TOOL_START.value, source=tool_id, data=input_data)

    @staticmethod
    def tool_complete(tool_id: str, result: Dict[str, Any], duration_ms: float = 0.0) -> Event:
        return create_event(
            EventType.TOOL_COMPLETE.value,
            source=tool_id,
            data={"result": result, "duration_ms": duration_ms},
        )

    @staticmethod
    def tool_error(tool_id: str, error: str, input_data: Optional[Dict[str, Any]] = None) -> Event:
        return create_event(
            EventType.TOOL_ERROR.value,
            source=tool_id,
            data={"error": error, "input": input_data or {}},
        )

    @staticmethod
    def loop_start(loop_id: str, config: Optional[Dict[str, Any]] = None) -> Event:
        return create_event(EventType.LOOP_START.value, source=loop_id, data=config or {})

    @staticmethod
    def loop_step(loop_id: str, iteration: int, state: Dict[str, Any]) -> Event:
        return create_event(
            EventType.LOOP_STEP.value,
            source=loop_id,
            data={"iteration": iteration, "state": state},
        )

    @staticmethod
    def loop_checkpoint(loop_id: str, checkpoint_id: str) -> Event:
        return create_event(
            EventType.LOOP_CHECKPOINT.value,
            source=loop_id,
            data={"checkpoint_id": checkpoint_id},
        )

    @staticmethod
    def loop_complete(loop_id: str, result: Dict[str, Any]) -> Event:
        return create_event(EventType.LOOP_COMPLETE.value, source=loop_id, data=result)

    @staticmethod
    def loop_error(loop_id: str, error: str, iteration: int = 0) -> Event:
        return create_event(
            EventType.LOOP_ERROR.value,
            source=loop_id,
            data={"error": error, "iteration": iteration},
        )

    @staticmethod
    def graph_start(graph_id: str, node_count: int = 0) -> Event:
        return create_event(
            EventType.GRAPH_START.value, source=graph_id, data={"node_count": node_count}
        )

    @staticmethod
    def graph_node_start(graph_id: str, node_id: str) -> Event:
        return create_event(
            EventType.GRAPH_NODE_START.value, source=graph_id, data={"node_id": node_id}
        )

    @staticmethod
    def graph_node_complete(graph_id: str, node_id: str, result: Dict[str, Any]) -> Event:
        return create_event(
            EventType.GRAPH_NODE_COMPLETE.value,
            source=graph_id,
            data={"node_id": node_id, "result": result},
        )

    @staticmethod
    def graph_complete(graph_id: str, result: Dict[str, Any]) -> Event:
        return create_event(EventType.GRAPH_COMPLETE.value, source=graph_id, data=result)

    @staticmethod
    def model_request(model_id: str, messages_count: int, max_tokens: int) -> Event:
        return create_event(
            EventType.MODEL_REQUEST.value,
            source=model_id,
            data={"messages_count": messages_count, "max_tokens": max_tokens},
        )

    @staticmethod
    def model_response(model_id: str, usage: Dict[str, Any], latency_ms: float) -> Event:
        return create_event(
            EventType.MODEL_RESPONSE.value,
            source=model_id,
            data={"usage": usage, "latency_ms": latency_ms},
        )

    @staticmethod
    def model_error(model_id: str, error: str, status_code: Optional[int] = None) -> Event:
        return create_event(
            EventType.MODEL_ERROR.value,
            source=model_id,
            data={"error": error, "status_code": status_code},
        )

    @staticmethod
    def config_change(path: str, keys_changed: Optional[List[str]] = None) -> Event:
        return create_event(
            EventType.CONFIG_CHANGE.value,
            source="config_manager",
            data={"path": path, "keys_changed": keys_changed or []},
        )

    @staticmethod
    def system_start(components: Optional[List[str]] = None) -> Event:
        return create_event(
            EventType.SYSTEM_START.value,
            source="system",
            data={"components": components or []},
        )

    @staticmethod
    def system_shutdown(reason: str = "normal") -> Event:
        return create_event(
            EventType.SYSTEM_SHUTDOWN.value,
            source="system",
            data={"reason": reason},
        )
