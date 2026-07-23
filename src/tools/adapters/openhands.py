"""
OpenHands (dev agent) adapter.

Wraps OpenHands (formerly OpenDevin) for autonomous software development.
OpenHands is an open-source platform for AI-powered software agents
that can write code, execute commands, and browse the web.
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
class OpenHandsConfig:
    """OpenHands adapter configuration.

    Attributes:
        binary: Path to the ``openhands`` CLI.
        docker_image: Docker image for sandboxed execution.
        model: LLM model.
        timeout: Execution timeout.
        workdir: Working directory.
        max_budget: Maximum token budget.
        sandbox_enabled: Run in Docker sandbox.
    """

    binary: str = "openhands"
    docker_image: str = "python:3.12-bookworm"
    model: str = "claude-sonnet-4-20250514"
    timeout: float = 600.0
    workdir: str = "."
    max_budget: float = 4.0
    sandbox_enabled: bool = True


class OpenHandsAdapter(BaseTool):
    """Adapter wrapping OpenHands for autonomous dev agent tasks.

    Provides:

    * **task** – execute a complete development task.
    * **code** – write or modify code.
    * **command** – run shell commands in sandbox.
    * **browse** – browse the web for research.

    OpenHands runs in a Docker sandbox for safety.
    """

    def __init__(self, config: Optional[OpenHandsConfig] = None) -> None:
        self._oh_config = config or OpenHandsConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="openhands",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._oh_config.timeout,
            max_retries=0,
            permissions={"code_execute", "file_read", "file_write"},
            tags={"coding", "agentic", "open-source"},
            sandbox_enabled=True,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._oh_config.binary)
        self._available = binary_path is not None
        if self._available:
            self._logger.info("OpenHands found at %s", binary_path)
        else:
            # try docker-based approach
            docker_path = shutil.which("docker")
            if docker_path:
                self._docker_available = True
                self._logger.info("OpenHands CLI not found; Docker available")
            else:
                self._logger.warning(
                    "OpenHands CLI and Docker not found"
                )

    async def teardown(self) -> None:
        self._logger.debug("OpenHandsAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Task description",
                },
                "operation": {
                    "type": "string",
                    "enum": ["task", "code", "command", "browse"],
                    "default": "task",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "model": {
                    "type": "string",
                },
                "max_budget": {
                    "type": "number",
                    "description": "Max token budget (in dollars)",
                },
                "sandbox": {
                    "type": "boolean",
                    "default": True,
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="dev_task",
                description="Execute a complete dev task via OpenHands",
                input_schema={"prompt": "string"},
                tags={"code", "agentic"},
            ),
            ToolCapability(
                name="dev_code",
                description="Write or modify code",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "generation"},
            ),
            ToolCapability(
                name="dev_command",
                description="Run commands in sandbox",
                input_schema={"prompt": "string"},
                tags={"code", "shell"},
            ),
            ToolCapability(
                name="dev_browse",
                description="Browse web for research",
                input_schema={"prompt": "string"},
                tags={"code", "research"},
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
        if not getattr(self, "_available", False):
            if not getattr(self, "_docker_available", False):
                return ToolResult(
                    status=ResultStatus.FAILURE,
                    error=ToolError(
                        ToolErrorCode.DEPENDENCY_MISSING,
                        "OpenHands is not installed and Docker is not available",
                    ),
                )
            return await self._run_docker(params, context)

        return await self._run_cli(params, context)

    async def _run_cli(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        cmd = [self._oh_config.binary]
        operation = params.get("operation", "task")

        model = params.get("model") or self._oh_config.model
        cmd.extend(["--model", model])

        budget = params.get("max_budget") or self._oh_config.max_budget
        cmd.extend(["--max-budget", str(budget)])

        if not params.get("sandbox", self._oh_config.sandbox_enabled):
            cmd.append("--no-sandbox")

        cmd.extend(["--task", params["prompt"]])

        env = os.environ.copy()
        self._logger.debug("Running OpenHands: %s", " ".join(cmd))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._oh_config.workdir,
                env=env,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._oh_config.timeout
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
                    f"OpenHands exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=stdout_text.strip(),
            metadata={"operation": operation, "via": "cli"},
        )

    async def _run_docker(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        docker_cmd = [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{context.workspace}:/workspace",
            "-w",
            "/workspace",
            self._oh_config.docker_image,
            "python",
            "-m",
            "openhands",
            "--task",
            params["prompt"],
        ]

        self._logger.debug("Running OpenHands via Docker")

        try:
            proc = await asyncio.create_subprocess_exec(
                *docker_cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._oh_config.timeout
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
                    f"OpenHands Docker exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=stdout_text.strip(),
            metadata={"via": "docker"},
        )

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["cli_available"] = getattr(self, "_available", False)
        base["docker_available"] = getattr(self, "_docker_available", False)
        return base
