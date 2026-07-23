"""
Cursor IDE adapter.

Wraps the Cursor IDE's command-line interface and LSP capabilities
for code generation, editing, and intelligent refactoring.  Communicates
with Cursor via its IPC socket or CLI commands.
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
class CursorConfig:
    """Cursor IDE adapter configuration.

    Attributes:
        binary: Path to the ``cursor`` CLI binary.
        ipc_socket: Path to the IPC socket for editor communication.
        timeout: Default command timeout.
        workdir: Working directory.
        env: Extra environment variables.
        model: LLM model to use within Cursor.
    """

    binary: str = "cursor"
    ipc_socket: str = "/tmp/cursor.sock"
    timeout: float = 60.0
    workdir: str = "."
    env: Dict[str, str] = field(default_factory=dict)
    model: str = ""


class CursorAdapter(BaseTool):
    """Adapter wrapping Cursor IDE capabilities.

    Provides:

    * **generate** – AI-powered code generation via Cursor's Cmd+K flow.
    * **edit** – inline code editing with natural language instructions.
    * **review** – code review using Cursor's AI.
    * **chat** – conversational coding via Cursor's chat panel.
    * **refactor** – intelligent refactoring suggestions.

    The adapter detects Cursor availability during setup and degrades
    gracefully when the IDE is not installed.
    """

    def __init__(self, config: Optional[CursorConfig] = None) -> None:
        self._cursor_config = config or CursorConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="cursor",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._cursor_config.timeout,
            max_retries=0,
            permissions={"code_execute", "file_read", "file_write"},
            tags={"coding", "ide", "cursor"},
            sandbox_enabled=False,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._cursor_config.binary)
        self._available = binary_path is not None
        if not self._available:
            self._logger.warning(
                "Cursor binary '%s' not found", self._cursor_config.binary
            )
        else:
            self._logger.info("Cursor found at %s", binary_path)

    async def teardown(self) -> None:
        self._logger.debug("CursorAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Instruction for code generation/editing",
                },
                "operation": {
                    "type": "string",
                    "enum": ["generate", "edit", "review", "chat", "refactor"],
                    "default": "generate",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Files to operate on",
                },
                "selection": {
                    "type": "object",
                    "properties": {
                        "file": {"type": "string"},
                        "start_line": {"type": "integer"},
                        "end_line": {"type": "integer"},
                    },
                    "description": "Code selection for inline editing",
                },
                "context": {
                    "type": "string",
                    "description": "Additional context",
                },
                "model": {
                    "type": "string",
                    "description": "Override model",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="code_generate",
                description="Generate code via Cursor AI",
                input_schema={"prompt": "string"},
                tags={"code", "generation", "ide"},
            ),
            ToolCapability(
                name="code_edit",
                description="Inline edit code via natural language",
                input_schema={"prompt": "string", "selection": "object"},
                tags={"code", "editing", "ide"},
            ),
            ToolCapability(
                name="code_review",
                description="AI code review via Cursor",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "review", "ide"},
            ),
            ToolCapability(
                name="code_refactor",
                description="Intelligent refactoring via Cursor",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "refactoring", "ide"},
            ),
            ToolCapability(
                name="code_chat",
                description="Conversational coding via Cursor chat",
                input_schema={"prompt": "string"},
                tags={"code", "chat", "ide"},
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
                    "Cursor IDE is not available on this system",
                ),
            )

        operation = params.get("operation", "generate")
        dispatch = {
            "generate": self._op_generate,
            "edit": self._op_edit,
            "review": self._op_review,
            "chat": self._op_chat,
            "refactor": self._op_refactor,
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

    async def _op_generate(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        return await self._run_cursor_cmd(
            ["--command", "generate", "--prompt", params["prompt"]],
            params,
            context,
        )

    async def _op_edit(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        selection = params.get("selection", {})
        cmd = ["--command", "edit", "--prompt", params["prompt"]]
        if selection.get("file"):
            cmd.extend(["--file", selection["file"]])
        if selection.get("start_line"):
            cmd.extend(["--start", str(selection["start_line"])])
        if selection.get("end_line"):
            cmd.extend(["--end", str(selection["end_line"])])
        return await self._run_cursor_cmd(cmd, params, context)

    async def _op_review(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        cmd = ["--command", "review"]
        files = params.get("files", [])
        for f in files:
            cmd.extend(["--file", f])
        cmd.extend(["--prompt", params["prompt"]])
        return await self._run_cursor_cmd(cmd, params, context)

    async def _op_chat(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        return await self._run_cursor_cmd(
            ["--command", "chat", "--message", params["prompt"]],
            params,
            context,
        )

    async def _op_refactor(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        cmd = ["--command", "refactor", "--prompt", params["prompt"]]
        files = params.get("files", [])
        for f in files:
            cmd.extend(["--file", f])
        return await self._run_cursor_cmd(cmd, params, context)

    async def _run_cursor_cmd(
        self,
        extra_args: List[str],
        params: Dict[str, Any],
        context: ToolContext,
    ) -> ToolResult:
        cmd = [self._cursor_config.binary] + extra_args
        env = os.environ.copy()
        env.update(self._cursor_config.env)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._cursor_config.workdir,
                env=env,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._cursor_config.timeout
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
                    f"Cursor exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=stdout_text.strip(),
            metadata={"return_code": proc.returncode},
        )

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        return base
