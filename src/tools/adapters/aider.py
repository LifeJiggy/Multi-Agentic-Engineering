"""
Aider (terminal pair programmer) adapter.

Wraps the ``aider`` CLI for AI pair programming in the terminal.
Aider is a popular open-source tool that edits code in your local
git repo via conversational AI.  This adapter exposes aider's
capabilities through the standard tool interface.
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
class AiderConfig:
    """Aider adapter configuration.

    Attributes:
        binary: Path to the ``aider`` binary.
        model: LLM model (e.g. ``"claude-sonnet-4-20250514"``).
        editor_model: Model for the editor role.
        auto_commit: Auto-commit changes after edits.
        git: Enable git integration.
        timeout: Command timeout.
        workdir: Working directory.
        env: Extra environment variables.
    """

    binary: str = "aider"
    model: str = "claude-sonnet-4-20250514"
    editor_model: str = ""
    auto_commit: bool = True
    git: bool = True
    timeout: float = 180.0
    workdir: str = "."
    env: Dict[str, str] = field(default_factory=dict)


class AiderAdapter(BaseTool):
    """Adapter wrapping the Aider pair programming CLI.

    Provides:

    * **code** – edit code files via natural language.
    * **ask** – ask questions about the codebase.
    * **architect** – architect-mode editing with a stronger model.

    Aider modifies files in-place and can auto-commit to git.
    """

    def __init__(self, config: Optional[AiderConfig] = None) -> None:
        self._aider_config = config or AiderConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="aider",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._aider_config.timeout,
            max_retries=0,
            permissions={"code_execute", "file_read", "file_write", "git"},
            tags={"coding", "pair-programming", "terminal"},
            sandbox_enabled=False,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._aider_config.binary)
        self._available = binary_path is not None
        if not self._available:
            self._logger.warning("Aider binary not found on PATH")
        else:
            self._logger.info("Aider found at %s", binary_path)
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._aider_config.binary,
                    "--version",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
                self._config.config["cli_version"] = stdout.decode().strip()
            except Exception:
                pass

    async def teardown(self) -> None:
        self._logger.debug("AiderAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Natural language instruction for code editing",
                },
                "mode": {
                    "type": "string",
                    "enum": ["code", "ask", "architect"],
                    "default": "code",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Files to include in context",
                },
                "message": {
                    "type": "string",
                    "description": "Message to send to aider",
                },
                "model": {
                    "type": "string",
                    "description": "Override model",
                },
                "auto_commit": {
                    "type": "boolean",
                    "description": "Override auto-commit setting",
                },
                "no_git": {
                    "type": "boolean",
                    "description": "Disable git integration for this run",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="pair_programming",
                description="AI pair programming via Aider",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "pair-programming"},
            ),
            ToolCapability(
                name="code_ask",
                description="Ask questions about the codebase",
                input_schema={"prompt": "string"},
                tags={"code", "question"},
            ),
            ToolCapability(
                name="code_architect",
                description="Architecture-level code editing",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "architecture"},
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
                    "Aider is not installed",
                ),
            )

        mode = params.get("mode", "code")
        cmd = self._build_command(params, context, mode)
        env = os.environ.copy()
        env.update(self._aider_config.env)

        self._logger.debug("Running aider: %s", " ".join(cmd))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._aider_config.workdir,
                env=env,
            )

            message = params.get("message") or params["prompt"]
            proc.stdin.write(message.encode() + b"\n")  # type: ignore
            await proc.stdin.drain()  # type: ignore
            proc.stdin.close()  # type: ignore

            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._aider_config.timeout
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
                    f"Aider exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=stdout_text.strip(),
            metadata={
                "mode": mode,
                "return_code": proc.returncode,
                "git": not params.get("no_git", False),
            },
        )

    def _build_command(
        self,
        params: Dict[str, Any],
        context: ToolContext,
        mode: str,
    ) -> List[str]:
        cmd = [self._aider_config.binary]

        model = params.get("model") or self._aider_config.model
        cmd.extend(["--model", model])

        editor = self._aider_config.editor_model
        if editor:
            cmd.extend(["--editor-model", editor])

        if mode == "ask":
            cmd.append("--ask")
        elif mode == "architect":
            cmd.append("--architect")

        auto_commit = params.get("auto_commit", self._aider_config.auto_commit)
        if not auto_commit:
            cmd.append("--no-auto-commits")

        if params.get("no_git"):
            cmd.append("--no-git")

        files = params.get("files", [])
        cmd.extend(files)

        return cmd

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        base["config"] = {
            "model": self._aider_config.model,
            "auto_commit": self._aider_config.auto_commit,
        }
        return base
