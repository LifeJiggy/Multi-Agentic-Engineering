"""WebSocket handler for real-time communication.

Provides WebSocket connection management, agent streaming,
graph execution updates, and message routing.
"""

import asyncio
import json
import logging
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

logger = logging.getLogger(__name__)


class MessageType(str, Enum):
    """WebSocket message types."""

    CONNECTED = "connected"
    PING = "ping"
    PONG = "pong"
    SUBSCRIBE = "subscribe"
    UNSUBSCRIBE = "unsubscribe"
    SUBSCRIBED = "subscribed"
    UNSUBSCRIBED = "unsubscribed"
    MESSAGE = "message"
    STREAM_UPDATE = "stream_update"
    GRAPH_UPDATE = "graph_update"
    AGENT_UPDATE = "agent_update"
    ERROR = "error"
    DISCONNECT = "disconnect"


class ConnectionState(str, Enum):
    """WebSocket connection states."""

    CONNECTING = "connecting"
    CONNECTED = "connected"
    CLOSING = "closing"
    CLOSED = "closed"


@dataclass
class WebSocketMessage:
    """Parsed WebSocket message."""

    type: MessageType
    data: dict[str, Any] = field(default_factory=dict)
    channel: str | None = None
    request_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        """Convert to dictionary for serialization."""
        result: dict[str, Any] = {
            "type": self.type.value,
            "data": self.data,
            "request_id": self.request_id,
            "timestamp": self.timestamp,
        }
        if self.channel is not None:
            result["channel"] = self.channel
        return result

    def to_json(self) -> str:
        """Serialize to JSON string."""
        return json.dumps(self.to_dict())

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "WebSocketMessage":
        """Create message from dictionary."""
        msg_type = MessageType(raw.get("type", "message"))
        return cls(
            type=msg_type,
            data=raw.get("data", {}),
            channel=raw.get("channel"),
            request_id=raw.get("request_id", str(uuid.uuid4())),
            timestamp=raw.get("timestamp", time.time()),
        )

    @classmethod
    def from_json(cls, raw: str) -> "WebSocketMessage":
        """Parse JSON string into message."""
        return cls.from_dict(json.loads(raw))


@dataclass
class ClientInfo:
    """Information about a connected WebSocket client."""

    connection_id: str
    user_id: str | None
    token: str | None
    connected_at: float = field(default_factory=time.time)
    last_heartbeat: float = field(default_factory=time.time)
    channels: set[str] = field(default_factory=set)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class Channel:
    """A pub/sub channel for message routing."""

    name: str
    subscribers: set[str] = field(default_factory=set)
    created_at: float = field(default_factory=time.time)

    @property
    def subscriber_count(self) -> int:
        return len(self.subscribers)

    def add_subscriber(self, connection_id: str) -> None:
        self.subscribers.add(connection_id)

    def remove_subscriber(self, connection_id: str) -> None:
        self.subscribers.discard(connection_id)


class ConnectionManager:
    """Manages WebSocket connections, channels, and message routing."""

    def __init__(self, heartbeat_interval: float = 30.0) -> None:
        """Initialize connection manager.

        Args:
            heartbeat_interval: Seconds between heartbeat checks.
        """
        self._connections: dict[str, Any] = {}
        self._client_info: dict[str, ClientInfo] = {}
        self._channels: dict[str, Channel] = {}
        self._heartbeat_interval = heartbeat_interval
        self._heartbeat_task: asyncio.Task[None] | None = None
        self._message_handlers: dict[MessageType, list[Callable[..., Any]]] = {}
        self._stats = {
            "total_connections": 0,
            "total_messages_sent": 0,
            "total_messages_received": 0,
        }
        logger.info("ConnectionManager initialized (heartbeat=%ss)", heartbeat_interval)

    @property
    def active_connections(self) -> int:
        """Number of active connections."""
        return len(self._connections)

    @property
    def active_channels(self) -> int:
        """Number of active channels."""
        return len(self._channels)

    @property
    def stats(self) -> dict[str, int]:
        """Connection statistics."""
        return {**self._stats, "active_connections": self.active_connections}

    async def connect(self, connection_id: str, websocket: Any, client_info: ClientInfo) -> None:
        """Register a new WebSocket connection.

        Args:
            connection_id: Unique connection identifier.
            websocket: The WebSocket instance.
            client_info: Client metadata.
        """
        self._connections[connection_id] = websocket
        self._client_info[connection_id] = client_info
        self._stats["total_connections"] += 1

        await self._send_personal(connection_id, WebSocketMessage(
            type=MessageType.CONNECTED,
            data={"connection_id": connection_id},
        ))

        if self._heartbeat_task is None or self._heartbeat_task.done():
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

        logger.info("Client connected: %s (total=%d)", connection_id, self.active_connections)

    async def disconnect(self, connection_id: str) -> None:
        """Remove a WebSocket connection.

        Args:
            connection_id: The connection to remove.
        """
        for channel_name in list(self._client_info.get(connection_id, ClientInfo("x", None, None)).channels):
            await self.unsubscribe(connection_id, channel_name)

        self._connections.pop(connection_id, None)
        self._client_info.pop(connection_id, None)

        logger.info("Client disconnected: %s (total=%d)", connection_id, self.active_connections)

    async def subscribe(self, connection_id: str, channel_name: str) -> None:
        """Subscribe a connection to a channel.

        Args:
            connection_id: The connection to subscribe.
            channel_name: Channel name to subscribe to.
        """
        if channel_name not in self._channels:
            self._channels[channel_name] = Channel(name=channel_name)

        channel = self._channels[channel_name]
        channel.add_subscriber(connection_id)

        client = self._client_info.get(connection_id)
        if client:
            client.channels.add(channel_name)

        await self._send_personal(connection_id, WebSocketMessage(
            type=MessageType.SUBSCRIBED,
            channel=channel_name,
            data={"subscriber_count": channel.subscriber_count},
        ))
        logger.info("Subscribed %s to channel %s", connection_id, channel_name)

    async def unsubscribe(self, connection_id: str, channel_name: str) -> None:
        """Unsubscribe a connection from a channel.

        Args:
            connection_id: The connection to unsubscribe.
            channel_name: Channel name to unsubscribe from.
        """
        channel = self._channels.get(channel_name)
        if channel:
            channel.remove_subscriber(connection_id)
            if channel.subscriber_count == 0:
                del self._channels[channel_name]

        client = self._client_info.get(connection_id)
        if client:
            client.channels.discard(channel_name)

        if connection_id in self._connections:
            await self._send_personal(connection_id, WebSocketMessage(
                type=MessageType.UNSUBSCRIBED,
                channel=channel_name,
            ))
        logger.info("Unsubscribed %s from channel %s", connection_id, channel_name)

    async def broadcast(self, channel_name: str, message: WebSocketMessage) -> int:
        """Broadcast a message to all subscribers of a channel.

        Args:
            channel_name: Channel to broadcast to.
            message: The message to broadcast.

        Returns:
            Number of recipients.
        """
        channel = self._channels.get(channel_name)
        if not channel:
            return 0

        sent = 0
        failed: list[str] = []
        for conn_id in list(channel.subscribers):
            success = await self._send_personal(conn_id, message)
            if success:
                sent += 1
            else:
                failed.append(conn_id)

        for conn_id in failed:
            await self.disconnect(conn_id)

        logger.debug("Broadcast to %s: sent=%d, failed=%d", channel_name, sent, len(failed))
        return sent

    async def send_personal(self, connection_id: str, message: WebSocketMessage) -> bool:
        """Send a message to a specific connection.

        Args:
            connection_id: Target connection.
            message: Message to send.

        Returns:
            True if sent successfully.
        """
        return await self._send_personal(connection_id, message)

    async def _send_personal(self, connection_id: str, message: WebSocketMessage) -> bool:
        """Internal send implementation."""
        websocket = self._connections.get(connection_id)
        if not websocket:
            return False

        try:
            await websocket.send_text(message.to_json())
            self._stats["total_messages_sent"] += 1
            return True
        except Exception:
            logger.warning("Failed to send to %s", connection_id)
            return False

    async def handle_message(self, connection_id: str, raw: str) -> None:
        """Process an incoming WebSocket message.

        Args:
            connection_id: Source connection.
            raw: Raw JSON string.
        """
        try:
            message = WebSocketMessage.from_json(raw)
        except (json.JSONDecodeError, ValueError) as e:
            await self._send_personal(connection_id, WebSocketMessage(
                type=MessageType.ERROR,
                data={"message": f"Invalid message: {e}"},
            ))
            return

        self._stats["total_messages_received"] += 1
        client = self._client_info.get(connection_id)
        if client:
            client.last_heartbeat = time.time()

        handlers = self._message_handlers.get(message.type, [])
        for handler in handlers:
            try:
                await handler(connection_id, message)
            except Exception:
                logger.exception("Handler error for %s", message.type)

        if message.type == MessageType.PING:
            await self._send_personal(connection_id, WebSocketMessage(
                type=MessageType.PONG,
            ))
        elif message.type == MessageType.SUBSCRIBE and message.channel:
            await self.subscribe(connection_id, message.channel)
        elif message.type == MessageType.UNSUBSCRIBE and message.channel:
            await self.unsubscribe(connection_id, message.channel)

    def on(self, message_type: MessageType) -> Callable[..., Any]:
        """Register a message handler decorator.

        Args:
            message_type: Message type to handle.

        Returns:
            Decorator function.
        """
        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            if message_type not in self._message_handlers:
                self._message_handlers[message_type] = []
            self._message_handlers[message_type].append(fn)
            return fn
        return decorator

    async def _heartbeat_loop(self) -> None:
        """Periodically check for dead connections."""
        while True:
            await asyncio.sleep(self._heartbeat_interval)
            now = time.time()
            stale: list[str] = []
            for conn_id, client in list(self._client_info.items()):
                elapsed = now - client.last_heartbeat
                if elapsed > self._heartbeat_interval * 3:
                    stale.append(conn_id)

            for conn_id in stale:
                logger.info("Removing stale connection: %s", conn_id)
                await self.disconnect(conn_id)

    def close(self) -> None:
        """Cancel heartbeat and clean up."""
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()


class WebSocketHandler:
    """High-level WebSocket handler with streaming support."""

    def __init__(self, manager: ConnectionManager | None = None) -> None:
        """Initialize WebSocket handler.

        Args:
            manager: Optional connection manager instance.
        """
        self._manager = manager or ConnectionManager()
        self._stream_buffers: dict[str, list[str]] = {}
        logger.info("WebSocketHandler initialized")

    @property
    def manager(self) -> ConnectionManager:
        return self._manager

    async def handle_connection(self, websocket: Any, token: str | None = None) -> None:
        """Handle a new WebSocket connection lifecycle.

        Args:
            websocket: WebSocket instance.
            token: Optional authentication token.
        """
        connection_id = str(uuid.uuid4())
        client_info = ClientInfo(
            connection_id=connection_id,
            user_id=None,
            token=token,
        )

        await self._manager.connect(connection_id, websocket, client_info)

        try:
            async for raw in websocket.iter_text():
                await self._manager.handle_message(connection_id, raw)
        except Exception:
            logger.debug("Connection closed: %s", connection_id)
        finally:
            await self._manager.disconnect(connection_id)

    async def stream_graph_execution(
        self,
        execution_id: str,
        graph_data: dict[str, Any],
        steps: AsyncIterator[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Stream graph execution progress to subscribed clients.

        Args:
            execution_id: Graph execution identifier.
            graph_data: Initial graph data.
            steps: Async iterator of execution steps.

        Returns:
            List of collected results.
        """
        channel = f"graph_{execution_id}"
        results: list[dict[str, Any]] = []
        total_nodes = len(graph_data.get("nodes", []))

        await self._manager.broadcast(channel, WebSocketMessage(
            type=MessageType.GRAPH_UPDATE,
            channel=channel,
            data={
                "execution_id": execution_id,
                "status": "started",
                "total_nodes": total_nodes,
                "progress": 0,
            },
        ))

        try:
            async for step in steps:
                results.append(step)
                progress = int((len(results) / total_nodes) * 100) if total_nodes > 0 else 100
                await self._manager.broadcast(channel, WebSocketMessage(
                    type=MessageType.GRAPH_UPDATE,
                    channel=channel,
                    data={
                        "execution_id": execution_id,
                        "status": "running",
                        "node_id": step.get("node_id"),
                        "node_status": step.get("status", "completed"),
                        "progress": min(progress, 99),
                        "output_preview": str(step.get("output", ""))[:200],
                    },
                ))
        except Exception as e:
            await self._manager.broadcast(channel, WebSocketMessage(
                type=MessageType.GRAPH_UPDATE,
                channel=channel,
                data={
                    "execution_id": execution_id,
                    "status": "failed",
                    "error": str(e),
                },
            ))
            raise

        await self._manager.broadcast(channel, WebSocketMessage(
            type=MessageType.GRAPH_UPDATE,
            channel=channel,
            data={
                "execution_id": execution_id,
                "status": "completed",
                "progress": 100,
                "total_results": len(results),
            },
        ))

        return results

    async def stream_agent_execution(
        self,
        execution_id: str,
        agent_config: dict[str, Any],
        steps: AsyncIterator[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Stream agent execution progress to subscribed clients.

        Args:
            execution_id: Agent execution identifier.
            agent_config: Agent configuration.
            steps: Async iterator of agent steps.

        Returns:
            List of collected step results.
        """
        channel = f"agent_{execution_id}"
        results: list[dict[str, Any]] = []
        step_count = 0

        await self._manager.broadcast(channel, WebSocketMessage(
            type=MessageType.AGENT_UPDATE,
            channel=channel,
            data={
                "execution_id": execution_id,
                "status": "started",
                "agent_name": agent_config.get("name", "unknown"),
                "max_iterations": agent_config.get("max_iterations", 10),
            },
        ))

        try:
            async for step in steps:
                step_count += 1
                step_data = {
                    "execution_id": execution_id,
                    "status": "running",
                    "step": step_count,
                    "type": step.get("type", "unknown"),
                    "tool": step.get("tool"),
                    "output_preview": str(step.get("output", ""))[:200],
                }
                results.append(step)

                await self._manager.broadcast(channel, WebSocketMessage(
                    type=MessageType.AGENT_UPDATE,
                    channel=channel,
                    data=step_data,
                ))
        except Exception as e:
            await self._manager.broadcast(channel, WebSocketMessage(
                type=MessageType.AGENT_UPDATE,
                channel=channel,
                data={
                    "execution_id": execution_id,
                    "status": "failed",
                    "error": str(e),
                    "step": step_count,
                },
            ))
            raise

        await self._manager.broadcast(channel, WebSocketMessage(
            type=MessageType.AGENT_UPDATE,
            channel=channel,
            data={
                "execution_id": execution_id,
                "status": "completed",
                "total_steps": step_count,
            },
        ))

        return results

    async def broadcast_update(
        self,
        channel: str,
        update_type: MessageType,
        data: dict[str, Any],
    ) -> int:
        """Broadcast a generic update to a channel.

        Args:
            channel: Target channel.
            update_type: Type of update message.
            data: Update payload.

        Returns:
            Number of recipients.
        """
        message = WebSocketMessage(type=update_type, channel=channel, data=data)
        return await self._manager.broadcast(channel, message)

    def get_stream_buffer(self, execution_id: str) -> list[str]:
        """Get accumulated stream data for an execution.

        Args:
            execution_id: Execution identifier.

        Returns:
            List of accumulated messages.
        """
        return self._stream_buffers.get(execution_id, [])

    def clear_stream_buffer(self, execution_id: str) -> None:
        """Clear stream buffer for an execution.

        Args:
            execution_id: Execution identifier.
        """
        self._stream_buffers.pop(execution_id, None)

    def get_connection_info(self, connection_id: str) -> ClientInfo | None:
        """Get info for a specific connection.

        Args:
            connection_id: Connection identifier.

        Returns:
            ClientInfo if found, None otherwise.
        """
        return self._manager._client_info.get(connection_id)

    def get_channel_subscribers(self, channel: str) -> int:
        """Get subscriber count for a channel.

        Args:
            channel: Channel name.

        Returns:
            Number of subscribers.
        """
        ch = self._manager._channels.get(channel)
        return ch.subscriber_count if ch else 0

    def shutdown(self) -> None:
        """Shut down the handler and clean up resources."""
        self._manager.close()
        self._stream_buffers.clear()
        logger.info("WebSocketHandler shut down")


class StreamingResponse:
    """Helper for streaming responses over WebSocket."""

    def __init__(self, handler: WebSocketHandler, connection_id: str) -> None:
        """Initialize streaming response helper.

        Args:
            handler: WebSocket handler instance.
            connection_id: Target connection.
        """
        self._handler = handler
        self._connection_id = connection_id
        self._buffer: list[str] = []
        self._sent = 0

    async def send_chunk(self, chunk: str) -> None:
        """Send a text chunk.

        Args:
            chunk: Text chunk to send.
        """
        self._buffer.append(chunk)
        await self._handler.manager.send_personal(self._connection_id, WebSocketMessage(
            type=MessageType.STREAM_UPDATE,
            data={"chunk": chunk, "index": self._sent},
        ))
        self._sent += 1

    async def send_json(self, data: dict[str, Any]) -> None:
        """Send a JSON chunk.

        Args:
            data: Data to send.
        """
        await self._handler.manager.send_personal(self._connection_id, WebSocketMessage(
            type=MessageType.STREAM_UPDATE,
            data=data,
        ))
        self._sent += 1

    async def close(self) -> None:
        """Close the stream."""
        await self._handler.manager.send_personal(self._connection_id, WebSocketMessage(
            type=MessageType.STREAM_UPDATE,
            data={"done": True, "total_chunks": self._sent},
        ))

    @property
    def chunk_count(self) -> int:
        return self._sent
