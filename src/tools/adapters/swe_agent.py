"""
SWE-Agent (research coding) adapter.

Wraps the SWE-Agent CLI for autonomous bug fixing on real-world GitHub
issues.  SWE-Agent is a research-grade tool from Princeton that can
browse repositories, understand issues, and generate patches.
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
class SWEAgentConfig:
    """SWE-Agent adapter configuration.

    Attributes:
        binary: Path to the ``swe-agent`` binary or Python module.
        python_bin: Python interpreter for running SWE-Agent.
        model: LLM model to use.
        timeout: Execution timeout.
        workdir: Working directory (where repos are cloned).
        max_steps: Maximum agent steps per task.
        config_file: Path to SWE-Agent config YAML.
    """

    binary: str = "swe-agent"
    python_bin: str = "python"
    model: str = "claude-sonnet-4-20250514"
    timeout: float = 600.0
    workdir: str = "."
    max_steps: int = 30
    config_file: str = ""


class SWEAgentAdapter(BaseTool):
    """Adapter wrapping SWE-Agent for research-grade bug fixing.

    Provides:

    * **solve** – solve a GitHub issue end-to-end.
    * **patch** – generate a patch for a specific problem.
    * **browse** – explore a repository.

    SWE-Agent clones the target repo, runs the agent, and produces
    a patch as output.
    """

    def __init__(self, config: Optional[SWEAgentConfig] = None) -> None:
        self._swe_config = config or SWEAgentConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="swe_agent",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._swe_config.timeout,
            max_retries=0,
            permissions={"code_execute", "file_read", "file_write", "git"},
            tags={"coding", "research", "bug-fixing"},
            sandbox_enabled=False,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        # check for swe-agent via python -m or direct binary
        self._available = False
        binary_path = shutil.which(self._swe_config.binary)
        if binary_path:
            self._available = True
        else:
            # try python -m sweagent
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._swe_config.python_bin,
                    "-m",
                    "sweagent",
                    "--help",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await asyncio.wait_for(proc.communicate(), timeout=10)
                self._available = proc.returncode == 0
            except Exception:
                pass

        if self._available:
            self._logger.info("SWE-Agent is available")
        else:
            self._logger.warning("SWE-Agent not found")

    async def teardown(self) -> None:
        self._logger.debug("SWEAgentAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Issue description or instruction",
                },
                "operation": {
                    "type": "string",
                    "enum": ["solve", "patch", "browse"],
                    "default": "solve",
                },
                "repo_url": {
                    "type": "string",
                    "description": "GitHub repository URL",
                },
                "issue_id": {
                    "type": "string",
                    "description": "GitHub issue number or URL",
                },
                "base_commit": {
                    "type": "string",
                    "description": "Base commit hash to start from",
                },
                "model": {
                    "type": "string",
                    "description": "Override model",
                },
                "max_steps": {
                    "type": "integer",
                    "description": "Override max agent steps",
                },
                "config_file": {
                    "type": "string",
                    "description": "Path to SWE-Agent config",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="swe_solve",
                description="Solve a GitHub issue end-to-end",
                input_schema={"prompt": "string", "repo_url": "string"},
                tags={"code", "bug-fixing", "research"},
            ),
            ToolCapability(
                name="swe_patch",
                description="Generate a patch for a specific problem",
                input_schema={"prompt": "string", "repo_url": "string"},
                tags={"code", "patching", "research"},
            ),
            ToolCapability(
                name="swe_browse",
                description="Explore a repository with SWE-Agent",
                input_schema={"prompt": "string", "repo_url": "string"},
                tags={"code", "exploration"},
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
                    "SWE-Agent is not installed",
                ),
            )

        operation = params.get("operation", "solve")
        cmd = self._build_command(params, context, operation)

        self._logger.debug("Running SWE-Agent: %s", " ".join(cmd))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._swe_config.workdir,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._swe_config.timeout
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
                    f"SWE-Agent exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        # try to extract patch from output
        patch = self._extract_patch(stdout_text)

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={
                "output": stdout_text.strip(),
                "patch": patch,
                "operation": operation,
            },
            metadata={
                "return_code": proc.returncode,
                "max_steps": params.get(
                    "max_steps", self._swe_config.max_steps
                ),
            },
        )

    def _build_command(
        self,
        params: Dict[str, Any],
        context: ToolContext,
        operation: str,
    ) -> List[str]:
        binary = shutil.which(self._swe_config.binary)
        if binary:
            cmd = [binary]
        else:
            cmd = [self._swe_config.python_bin, "-m", "sweagent"]

        cmd.extend(["--agent", "SWE-agent"])

        model = params.get("model") or self._swe_config.model
        cmd.extend(["--model", model])

        max_steps = params.get("max_steps") or self._swe_config.max_steps
        cmd.extend(["--max-chars", str(max_steps * 1000)])

        config = params.get("config_file") or self._swe_config.config_file
        if config:
            cmd.extend(["--config", config])

        repo = params.get("repo_url", "")
        if repo:
            cmd.extend(["--repo", repo])

        issue = params.get("issue_id", "")
        if issue:
            cmd.extend(["--issue", issue])

        base = params.get("base_commit", "")
        if base:
            cmd.extend(["--base-commit", base])

        if operation == "browse":
            cmd.extend(["--mode", "browse"])

        cmd.extend(["--instruction", params["prompt"]])
        return cmd

    def _extract_patch(self, output: str) -> Optional[str]:
        """Try to extract a diff/patch from the agent output."""
        lines = output.split("\n")
        patch_lines: List[str] = []
        in_patch = False
        for line in lines:
            if line.startswith("diff --git"):
                in_patch = True
            if in_patch:
                patch_lines.append(line)
                if line.startswith("-- ") and len(patch_lines) > 3:
                    break
        return "\n".join(patch_lines) if patch_lines else None

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        return base
