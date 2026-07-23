"""
Continue (open-source IDE agent) adapter.

Wraps the Continue CLI / MCP server for code completion, chat, editing,
and codebase indexing.  Continue is an open-source alternative to Copilot
that works with any LLM provider and integrates into VS Code and JetBrains.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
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
class ContinueConfig:
    """Continue adapter configuration.

    Attributes:
        binary: Path to the ``continue`` CLI.
        api_base: Base URL for the Continue server.
        api_key: API key for the LLM backend.
        provider: LLM provider name.
        model: Model identifier.
        timeout: Command timeout.
        workdir: Working directory.
    """

    binary: str = "continue"
    api_base: str = "http://localhost:8001"
    api_key: str = ""
    provider: str = "anthropic"
    model: str = "claude-sonnet-4-20250514"
    timeout: float = 60.0
    workdir: str = "."


class ContinueAdapter(BaseTool):
    """Adapter wrapping the Continue open-source IDE agent.

    Provides:

    * **autocomplete** – code completion at cursor.
    * **chat** – conversational coding assistance.
    * **edit** – inline editing with natural language.
    * **index** – index codebase for retrieval.

    Tries CLI first, then falls back to the HTTP API.
    """

    def __init__(self, config: Optional[ContinueConfig] = None) -> None:
        self._cont_config = config or ContinueConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="continue_dev",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._cont_config.timeout,
            max_retries=1,
            permissions={"code_execute", "file_read"},
            tags={"coding", "ide", "open-source"},
            sandbox_enabled=True,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._cont_config.binary)
        self._cli_available = binary_path is not None
        # also check if the HTTP server is running
        self._server_available = await self._check_server()
        self._available = self._cli_available or self._server_available
        self._logger.info(
            "Continue: cli=%s server=%s",
            self._cli_available,
            self._server_available,
        )

    async def _check_server(self) -> bool:
        try:
            import aiohttp

            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{self._cont_config.api_base}/health",
                    timeout=aiohttp.ClientTimeout(total=3),
                ) as resp:
                    return resp.status == 200
        except Exception:
            return False

    async def teardown(self) -> None:
        self._logger.debug("ContinueAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Instruction or question",
                },
                "operation": {
                    "type": "string",
                    "enum": ["autocomplete", "chat", "edit", "index"],
                    "default": "chat",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Files for context",
                },
                "language": {
                    "type": "string",
                    "description": "Programming language",
                },
                "cursor_position": {
                    "type": "object",
                    "properties": {
                        "file": {"type": "string"},
                        "line": {"type": "integer"},
                        "character": {"type": "integer"},
                    },
                },
                "model": {
                    "type": "string",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="code_autocomplete",
                description="AI code completion",
                input_schema={"prompt": "string", "language": "string"},
                tags={"code", "completion"},
            ),
            ToolCapability(
                name="code_chat",
                description="Conversational coding assistance",
                input_schema={"prompt": "string"},
                tags={"code", "chat"},
            ),
            ToolCapability(
                name="code_edit",
                description="Inline editing via natural language",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "editing"},
            ),
            ToolCapability(
                name="code_index",
                description="Index codebase for retrieval",
                input_schema={},
                tags={"code", "indexing"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        if not params.get("prompt", "").strip():
            raise ToolValidationError("Prompt must not be empty")
        return params

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        if not self._available:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.DEPENDENCY_MISSING,
                    "Continue CLI or server not available",
                ),
            )

        if self._server_available:
            return await self._run_api(params, context)
        return await self._run_cli(params, context)

    async def _run_cli(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        operation = params.get("operation", "chat")
        cmd = [
            self._cont_config.binary,
            operation,
            "--prompt",
            params["prompt"],
        ]
        lang = params.get("language")
        if lang:
            cmd.extend(["--language", lang])

        env = os.environ.copy()
        if self._cont_config.api_key:
            env["CONTINUE_API_KEY"] = self._cont_config.api_key

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._cont_config.workdir,
                env=env,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._cont_config.timeout
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolTimeoutError(),
            )

        stdout_text = stdout.decode(errors="replace")
        stderr_text = stderr.decode(errors="replace")

        if proc.returncode != 0:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.EXECUTION_ERROR,
                    f"Continue exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=stdout_text.strip(),
            metadata={"operation": operation, "via": "cli"},
        )

    async def _run_api(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        import aiohttp

        operation = params.get("operation", "chat")
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if self._cont_config.api_key:
            headers["Authorization"] = f"Bearer {self._cont_config.api_key}"

        payload = {
            "prompt": params["prompt"],
            "operation": operation,
            "model": params.get("model") or self._cont_config.model,
        }
        files = params.get("files")
        if files:
            payload["files"] = files

        try:
            async with aiohttp.ClientSession() as session:
                url = f"{self._cont_config.api_base}/v1/{operation}"
                async with session.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(
                        total=self._cont_config.timeout
                    ),
                ) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        return ToolResult(
                            status=ResultStatus.FAILURE,
                            error=ToolError(
                                ToolErrorCode.NETWORK_ERROR,
                                f"Continue API returned {resp.status}",
                                details={"response": body[:1000]},
                            ),
                        )
                    data = await resp.json()
                    return ToolResult(
                        status=ResultStatus.SUCCESS,
                        data=data,
                        metadata={"operation": operation, "via": "api"},
                    )
        except aiohttp.ClientError as exc:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NETWORK_ERROR, str(exc), cause=exc
                ),
            )

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["cli_available"] = getattr(self, "_cli_available", False)
        base["server_available"] = getattr(self, "_server_available", False)
        return base
