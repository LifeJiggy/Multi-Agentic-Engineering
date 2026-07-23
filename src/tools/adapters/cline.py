"""
Cline (VS Code agent) adapter.

Wraps Cline's capabilities for autonomous coding within VS Code.
Cline is an agentic coding assistant that can create/edit files,
execute commands, and browse the web — all controlled by natural language.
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
class ClineConfig:
    """Cline adapter configuration.

    Attributes:
        binary: Path to the Cline CLI or MCP server.
        api_key: API key for the underlying LLM.
        provider: LLM provider (``"anthropic"``, ``"openai"``, etc.).
        model: Model identifier.
        auto_approve: Auto-approve tool calls without confirmation.
        allowed_tools: Tools Cline may use (``"read_file"``, ``"write_file"``, etc.).
        timeout: Command timeout.
        workdir: Working directory.
    """

    binary: str = "cline"
    api_key: str = ""
    provider: str = "anthropic"
    model: str = "claude-sonnet-4-20250514"
    auto_approve: bool = True
    allowed_tools: List[str] = field(
        default_factory=lambda: [
            "read_file",
            "write_file",
            "list_files",
            "search_files",
            "run_terminal_command",
        ]
    )
    timeout: float = 120.0
    workdir: str = "."


class ClineAdapter(BaseTool):
    """Adapter wrapping Cline's agentic coding capabilities.

    Provides:

    * **code** – generate or edit code via Cline agent.
    * **explore** – explore the codebase.
    * **fix** – fix bugs or issues.
    * **refactor** – refactor code.
    * **test** – create or run tests.

    Cline operates as an MCP server; the adapter communicates with it
    via stdio JSON-RPC or CLI commands.
    """

    def __init__(self, config: Optional[ClineConfig] = None) -> None:
        self._cline_config = config or ClineConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="cline",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._cline_config.timeout,
            max_retries=1,
            permissions={"code_execute", "file_read", "file_write"},
            tags={"coding", "vscode", "agentic"},
            sandbox_enabled=True,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._cline_config.binary)
        self._available = binary_path is not None
        if not self._available:
            self._logger.warning("Cline binary not found on PATH")
        else:
            self._logger.info("Cline found at %s", binary_path)

    async def teardown(self) -> None:
        self._logger.debug("ClineAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Natural language instruction",
                },
                "operation": {
                    "type": "string",
                    "enum": ["code", "explore", "fix", "refactor", "test"],
                    "default": "code",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Files to operate on",
                },
                "model": {
                    "type": "string",
                    "description": "Override model",
                },
                "auto_approve": {
                    "type": "boolean",
                    "description": "Auto-approve tool calls",
                },
                "context": {
                    "type": "string",
                    "description": "Additional context",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="agentic_code",
                description="Autonomous coding via Cline agent",
                input_schema={"prompt": "string"},
                tags={"code", "agentic", "vscode"},
            ),
            ToolCapability(
                name="code_explore",
                description="Explore codebase structure",
                input_schema={"prompt": "string"},
                tags={"code", "exploration"},
            ),
            ToolCapability(
                name="code_fix",
                description="Fix bugs via Cline",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "debugging"},
            ),
            ToolCapability(
                name="code_refactor",
                description="Refactor code via Cline",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "refactoring"},
            ),
            ToolCapability(
                name="code_test",
                description="Create and run tests",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "testing"},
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
                    "Cline is not installed or not on PATH",
                ),
            )

        operation = params.get("operation", "code")
        cmd = self._build_command(params, context)

        self._logger.debug("Running cline: %s", " ".join(cmd))

        env = os.environ.copy()
        api_key = self._cline_config.api_key or os.environ.get(
            "CLINE_API_KEY", ""
        )
        if api_key:
            env["CLINE_API_KEY"] = api_key

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._cline_config.workdir,
                env=env,
            )
            prompt_data = json.dumps(
                {
                    "prompt": params["prompt"],
                    "operation": operation,
                    "files": params.get("files", []),
                    "auto_approve": params.get(
                        "auto_approve", self._cline_config.auto_approve
                    ),
                }
            ).encode()
            proc.stdin.write(prompt_data)  # type: ignore
            await proc.stdin.drain()  # type: ignore
            proc.stdin.close()  # type: ignore

            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._cline_config.timeout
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
                    f"Cline exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        try:
            data = json.loads(stdout_text)
        except (json.JSONDecodeError, TypeError):
            data = stdout_text.strip()

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=data,
            metadata={
                "operation": operation,
                "return_code": proc.returncode,
            },
        )

    def _build_command(
        self, params: Dict[str, Any], context: ToolContext
    ) -> List[str]:
        cmd = [self._cline_config.binary]

        model = params.get("model") or self._cline_config.model
        cmd.extend(["--model", model])

        if self._cline_config.auto_approve:
            cmd.append("--auto-approve")

        for tool in self._cline_config.allowed_tools:
            cmd.extend(["--allow-tool", tool])

        cmd.append("--json-input")
        return cmd

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        return base
