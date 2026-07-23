"""
Devin (autonomous software engineer) adapter.

Wraps the Devin API for fully autonomous software engineering tasks.
Devin can plan, write code, run tests, and deploy — operating as a
complete AI software engineer.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

from ..base import (
    BaseTool,
    ResultStatus,
    ToolCapability,
    ToolConfig,
    ToolContext,
    ToolError,
    ToolErrorCode,
    ToolResult,
    ToolValidationError,
)

logger = logging.getLogger(__name__)


@dataclass
class DevinConfig:
    """Devin adapter configuration.

    Attributes:
        api_base: Devin API base URL.
        api_key: Authentication token.
        team_id: Devin team identifier.
        timeout: Request timeout (long-running tasks use polling).
        poll_interval: Seconds between status polls.
        max_poll_time: Maximum seconds to wait for task completion.
    """

    api_base: str = "https://api.devin.ai"
    api_key: str = ""
    team_id: str = ""
    timeout: float = 30.0
    poll_interval: float = 5.0
    max_poll_time: float = 600.0


class DevinAdapter(BaseTool):
    """Adapter wrapping Devin's autonomous engineering API.

    Provides:

    * **task** – submit a complete engineering task.
    * **status** – check task status.
    * **chat** – converse with Devin about a task.
    * **fix** – have Devin fix a specific bug.
    * **review** – have Devin review code.

    Devin operates asynchronously: submit a task, poll for status,
    retrieve results.
    """

    def __init__(self, config: Optional[DevinConfig] = None) -> None:
        self._devin_config = config or DevinConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="devin",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._devin_config.max_poll_time,
            max_retries=1,
            permissions={"code_execute", "file_read", "file_write", "network"},
            tags={"coding", "autonomous", "saas"},
            sandbox_enabled=True,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        self._token = self._devin_config.api_key or os.environ.get(
            "DEVIN_API_KEY", ""
        )
        self._available = bool(self._token)
        if self._available:
            self._logger.info("Devin API token found")
        else:
            self._logger.warning("No Devin API token configured")

    async def teardown(self) -> None:
        self._logger.debug("DevinAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Task description for Devin",
                },
                "operation": {
                    "type": "string",
                    "enum": ["task", "status", "chat", "fix", "review"],
                    "default": "task",
                },
                "session_id": {
                    "type": "string",
                    "description": "Devin session ID (for status/chat)",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Files for context",
                },
                "context": {
                    "type": "string",
                    "description": "Additional context",
                },
                "repo_url": {
                    "type": "string",
                    "description": "Repository URL to work on",
                },
                "auto_poll": {
                    "type": "boolean",
                    "default": True,
                    "description": "Automatically poll until task completes",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="autonomous_task",
                description="Submit a complete engineering task to Devin",
                input_schema={"prompt": "string"},
                tags={"code", "autonomous"},
            ),
            ToolCapability(
                name="autonomous_fix",
                description="Have Devin fix a bug autonomously",
                input_schema={"prompt": "string"},
                tags={"code", "debugging", "autonomous"},
            ),
            ToolCapability(
                name="autonomous_review",
                description="Have Devin review code",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "review", "autonomous"},
            ),
            ToolCapability(
                name="autonomous_chat",
                description="Converse with Devin about a task",
                input_schema={"prompt": "string", "session_id": "string"},
                tags={"code", "chat", "autonomous"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        if not params.get("prompt", "").strip():
            raise ToolValidationError("Prompt must not be empty")
        operation = params.get("operation", "task")
        if operation == "status" and not params.get("session_id"):
            raise ToolValidationError(
                "Status check requires a session_id"
            )
        return params

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        if not self._available:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.CONFIGURATION_ERROR,
                    "No Devin API key configured",
                ),
            )

        operation = params.get("operation", "task")
        dispatch = {
            "task": self._op_task,
            "status": self._op_status,
            "chat": self._op_chat,
            "fix": self._op_fix,
            "review": self._op_review,
        }
        handler = dispatch.get(operation)
        if handler is None:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.UNSUPPORTED_OPERATION,
                    f"Operation '{operation}' not supported",
                ),
            )
        return await handler(params, context)

    async def _api_request(
        self, endpoint: str, payload: Dict[str, Any], *, method: str = "POST"
    ) -> Any:
        import aiohttp

        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }
        url = f"{self._devin_config.api_base}{endpoint}"

        try:
            async with aiohttp.ClientSession() as session:
                async with session.request(
                    method,
                    url,
                    headers=headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(
                        total=self._devin_config.timeout
                    ),
                ) as resp:
                    if resp.status not in (200, 201):
                        body = await resp.text()
                        raise ToolError(
                            ToolErrorCode.NETWORK_ERROR,
                            f"Devin API returned {resp.status}",
                            details={"response": body[:1000]},
                        )
                    return await resp.json()
        except aiohttp.ClientError as exc:
            raise ToolError(
                ToolErrorCode.NETWORK_ERROR, str(exc), cause=exc
            )

    async def _op_task(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        payload: Dict[str, Any] = {"prompt": params["prompt"]}
        repo = params.get("repo_url")
        if repo:
            payload["repo_url"] = repo
        files = params.get("files")
        if files:
            payload["files"] = files

        try:
            data = await self._api_request("/api/v1/sessions", payload)
        except ToolError as exc:
            return ToolResult(status=ResultStatus.FAILURE, error=exc)

        session_id = data.get("session_id", data.get("id", ""))

        if not params.get("auto_poll", True):
            return ToolResult(
                status=ResultStatus.SUCCESS,
                data={"session_id": session_id, "status": "submitted"},
            )

        # poll for completion
        result = await self._poll_session(session_id)
        return result

    async def _poll_session(self, session_id: str) -> ToolResult:
        elapsed = 0.0
        while elapsed < self._devin_config.max_poll_time:
            await asyncio.sleep(self._devin_config.poll_interval)
            elapsed += self._devin_config.poll_interval
            try:
                data = await self._api_request(
                    f"/api/v1/sessions/{session_id}",
                    {},
                    method="GET",
                )
                status = data.get("status", "unknown")
                if status in ("completed", "done", "success"):
                    return ToolResult(
                        status=ResultStatus.SUCCESS,
                        data=data,
                        metadata={"session_id": session_id, "poll_time": elapsed},
                    )
                elif status in ("failed", "error"):
                    return ToolResult(
                        status=ResultStatus.FAILURE,
                        error=ToolError(
                            ToolErrorCode.EXECUTION_ERROR,
                            f"Devin task failed: {data.get('error', 'unknown')}",
                        ),
                    )
            except ToolError:
                continue

        return ToolResult(
            status=ResultStatus.FAILURE,
            error=ToolTimeoutError(
                f"Devin task did not complete within {self._devin_config.max_poll_time}s"
            ),
        )

    async def _op_status(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        session_id = params["session_id"]
        try:
            data = await self._api_request(
                f"/api/v1/sessions/{session_id}", {}, method="GET"
            )
            return ToolResult(status=ResultStatus.SUCCESS, data=data)
        except ToolError as exc:
            return ToolResult(status=ResultStatus.FAILURE, error=exc)

    async def _op_chat(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        session_id = params.get("session_id", "")
        payload = {"message": params["prompt"]}
        try:
            data = await self._api_request(
                f"/api/v1/sessions/{session_id}/messages", payload
            )
            return ToolResult(status=ResultStatus.SUCCESS, data=data)
        except ToolError as exc:
            return ToolResult(status=ResultStatus.FAILURE, error=exc)

    async def _op_fix(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        prompt = f"Fix this bug: {params['prompt']}"
        files = params.get("files", [])
        ctx = params.get("context", "")
        if ctx:
            prompt = f"{prompt}\n\nContext: {ctx}"
        sub_params = {**params, "prompt": prompt, "operation": "task"}
        if files:
            sub_params["files"] = files
        return await self._op_task(sub_params, context)

    async def _op_review(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        prompt = f"Review this code: {params['prompt']}"
        sub_params = {**params, "prompt": prompt, "operation": "task"}
        return await self._op_task(sub_params, context)

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["token_available"] = bool(getattr(self, "_token", ""))
        return base
