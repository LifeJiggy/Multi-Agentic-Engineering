"""
Claude Code CLI adapter.

Connects to the Claude Code CLI (`claude`) for autonomous coding tasks.
Supports single-shot print mode, interactive sessions, and background runs.
Declares capabilities for code generation, editing, review, and testing.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import tempfile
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
class ClaudeCodeConfig:
    """Claude Code adapter configuration.

    Attributes:
        binary: Path to the ``claude`` binary.
        model: Model name (e.g. ``"claude-sonnet-4-20250514"``).
        max_tokens: Maximum tokens per response.
        timeout: Default timeout for single-shot commands.
        sandbox: Sandbox mode (``"default"`` or ``"permissive"``).
        allowed_tools: List of tool names Claude Code may use.
        workdir: Working directory for command execution.
        env: Extra environment variables passed to the process.
    """

    binary: str = "claude"
    model: str = "claude-sonnet-4-20250514"
    max_tokens: int = 8192
    timeout: float = 120.0
    sandbox: str = "default"
    allowed_tools: List[str] = field(default_factory=list)
    workdir: str = "."
    env: Dict[str, str] = field(default_factory=dict)


class ClaudeCodeAdapter(BaseTool):
    """Adapter that wraps the Claude Code CLI.

    Provides three execution modes:

    * **print** – non-interactive single-shot prompt.
    * **interactive** – persistent REPL session via ``-p`` pipe.
    * **background** – long-running task with ``--bg``.

    The adapter auto-detects the binary path and verifies the CLI is
    available during ``setup()``.
    """

    _config_instance: Optional[ToolConfig] = None

    def __init__(self, config: Optional[ClaudeCodeConfig] = None) -> None:
        self._cc_config = config or ClaudeCodeConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="claude_code",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._cc_config.timeout,
            max_retries=1,
            permissions={"code_execute", "file_read", "file_write"},
            tags={"coding", "cli", "anthropic"},
            sandbox_enabled=True,
            config={
                "binary": self._cc_config.binary,
                "model": self._cc_config.model,
            },
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._cc_config.binary)
        if binary_path is None:
            self._logger.warning(
                "Claude Code binary '%s' not found on PATH; "
                "adapter will fail at execution time.",
                self._cc_config.binary,
            )
            self._available = False
        else:
            self._available = True
            self._logger.info("Claude Code binary found at %s", binary_path)

        # verify version
        try:
            proc = await asyncio.create_subprocess_exec(
                self._cc_config.binary,
                "--version",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
            version_str = stdout.decode().strip()
            self._logger.info("Claude Code version: %s", version_str)
            self._config.config["cli_version"] = version_str
        except Exception as exc:
            self._logger.debug("Could not read version: %s", exc)

    async def teardown(self) -> None:
        self._logger.debug("ClaudeCodeAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "The prompt / instruction for Claude Code",
                },
                "mode": {
                    "type": "string",
                    "enum": ["print", "interactive", "background"],
                    "default": "print",
                    "description": "Execution mode",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "File paths to include in context",
                },
                "model": {
                    "type": "string",
                    "description": "Override model for this call",
                },
                "max_tokens": {
                    "type": "integer",
                    "description": "Override max tokens",
                },
                "allowed_tools": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Tool names allowed for this execution",
                },
                "system_prompt": {
                    "type": "string",
                    "description": "Additional system prompt to prepend",
                },
                "output_format": {
                    "type": "string",
                    "enum": ["text", "json"],
                    "default": "text",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="code_generate",
                description="Generate code from a natural-language prompt",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "generation"},
            ),
            ToolCapability(
                name="code_edit",
                description="Edit existing code based on instructions",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "editing"},
            ),
            ToolCapability(
                name="code_review",
                description="Review code for issues and improvements",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "review"},
            ),
            ToolCapability(
                name="code_test",
                description="Write and run tests",
                input_schema={"prompt": "string"},
                tags={"code", "testing"},
            ),
            ToolCapability(
                name="code_explain",
                description="Explain how code works",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "education"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        prompt = params.get("prompt", "")
        if not prompt.strip():
            raise ToolValidationError("Prompt must not be empty")
        mode = params.get("mode", "print")
        if mode not in ("print", "interactive", "background"):
            raise ToolValidationError(f"Unknown mode: {mode}")
        return params

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        mode = params.get("mode", "print")
        if mode == "print":
            return await self._execute_print(params, context)
        elif mode == "interactive":
            return await self._execute_interactive(params, context)
        elif mode == "background":
            return await self._execute_background(params, context)
        else:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.UNSUPPORTED_OPERATION,
                    f"Mode '{mode}' not implemented",
                ),
            )

    async def _execute_print(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        """Single-shot print mode execution."""
        cmd = self._build_command(params, context)
        self._logger.debug("Running claude (print): %s", " ".join(cmd))

        env = os.environ.copy()
        env.update(self._cc_config.env)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._cc_config.workdir,
                env=env,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(),
                timeout=self._cc_config.timeout,
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise

        stdout_text = stdout.decode(errors="replace")
        stderr_text = stderr.decode(errors="replace")

        if proc.returncode != 0:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.EXECUTION_ERROR,
                    f"Claude Code exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        parsed = self._parse_output(stdout_text, params.get("output_format", "text"))
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=parsed,
            metadata={
                "return_code": proc.returncode,
                "stderr": stderr_text[:500] if stderr_text else "",
            },
        )

    async def _execute_interactive(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        """Interactive mode: start a persistent session."""
        cmd = self._build_command(params, context, interactive=True)
        env = os.environ.copy()
        env.update(self._cc_config.env)

        session_id = context.session_id or "default"
        self._logger.info("Starting interactive session: %s", session_id)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._cc_config.workdir,
                env=env,
            )
            prompt = params["prompt"].encode() + b"\n"
            proc.stdin.write(prompt)  # type: ignore
            await proc.stdin.drain()  # type: ignore
            proc.stdin.close()  # type: ignore

            stdout, stderr = await asyncio.wait_for(
                proc.communicate(),
                timeout=self._cc_config.timeout,
            )
            return ToolResult(
                status=ResultStatus.SUCCESS,
                data=stdout.decode(errors="replace"),
                metadata={
                    "mode": "interactive",
                    "session_id": session_id,
                    "return_code": proc.returncode,
                },
            )
        except asyncio.TimeoutError:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolTimeoutError(),
            )

    async def _execute_background(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        """Background mode: fire-and-forget with a result file."""
        cmd = self._build_command(params, context, background=True)
        env = os.environ.copy()
        env.update(self._cc_config.env)

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=context.workspace or self._cc_config.workdir,
            env=env,
        )
        self._logger.info(
            "Background task started (pid=%s)", proc.pid
        )
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"pid": proc.pid, "status": "started"},
            metadata={"mode": "background"},
        )

    # ---- command builder ----

    def _build_command(
        self,
        params: Dict[str, Any],
        context: ToolContext,
        *,
        interactive: bool = False,
        background: bool = False,
    ) -> List[str]:
        cmd = [self._cc_config.binary]

        if interactive:
            cmd.append("-p")
        elif background:
            cmd.append("--bg")

        model = params.get("model") or self._cc_config.model
        if model:
            cmd.extend(["--model", model])

        max_tokens = params.get("max_tokens") or self._cc_config.max_tokens
        if max_tokens:
            cmd.extend(["--max-tokens", str(max_tokens)])

        if params.get("output_format") == "json":
            cmd.append("--output-format")
            cmd.append("json")

        allowed = params.get("allowed_tools") or self._cc_config.allowed_tools
        for tool_name in allowed:
            cmd.extend(["--allowedTools", tool_name])

        # inject file context
        files = params.get("files", [])
        prompt = params["prompt"]
        if files:
            file_context = "\n".join(f"File: {f}" for f in files)
            prompt = f"{file_context}\n\n{prompt}"

        cmd.extend(["-p", prompt])
        return cmd

    # ---- output parsing ----

    def _parse_output(self, raw: str, fmt: str) -> Any:
        if fmt == "json":
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return {"raw": raw, "parse_error": True}
        return raw.strip()

    # ---- health check ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        base["config"] = {
            "binary": self._cc_config.binary,
            "model": self._cc_config.model,
        }
        return base
