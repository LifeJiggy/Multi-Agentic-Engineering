"""
Agentless (baseline comparison) adapter.

Wraps the Agentless approach for baseline comparison in research
evaluations.  Agentless is a simpler, non-agentic approach to program
repair that uses localization + generation without iterative interaction.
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
class AgentlessConfig:
    """Agentless adapter configuration.

    Attributes:
        binary: Path to the ``agentless`` CLI or script.
        python_bin: Python interpreter.
        model: LLM model for generation.
        timeout: Execution timeout.
        workdir: Working directory.
        num_samples: Number of patch samples to generate.
        skip_localization: Skip fault localization step.
    """

    binary: str = "agentless"
    python_bin: str = "python"
    model: str = "claude-sonnet-4-20250514"
    timeout: float = 300.0
    workdir: str = "."
    num_samples: int = 10
    skip_localization: bool = False


class AgentlessAdapter(BaseTool):
    """Adapter wrapping the Agentless baseline approach.

    Provides:

    * **repair** – end-to-end repair (localize + generate + filter).
    * **localize** – run localization only.
    * **generate** – generate patches for known locations.
    * **filter** – filter patch candidates.

    Agentless is designed as a non-agentic baseline for comparison
    with more sophisticated approaches like SWE-Agent.
    """

    def __init__(self, config: Optional[AgentlessConfig] = None) -> None:
        self._al_config = config or AgentlessConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="agentless",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._al_config.timeout,
            max_retries=0,
            permissions={"code_execute", "file_read", "file_write", "git"},
            tags={"coding", "baseline", "research", "repair"},
            sandbox_enabled=False,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._al_config.binary)
        self._available = binary_path is not None
        if not self._available:
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._al_config.python_bin,
                    "-m",
                    "agentless",
                    "--help",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await asyncio.wait_for(proc.communicate(), timeout=10)
                self._available = proc.returncode == 0
            except Exception:
                pass

        if self._available:
            self._logger.info("Agentless is available")
        else:
            self._logger.warning("Agentless not found")

    async def teardown(self) -> None:
        self._logger.debug("AgentlessAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Issue description or bug report",
                },
                "operation": {
                    "type": "string",
                    "enum": ["repair", "localize", "generate", "filter"],
                    "default": "repair",
                },
                "repo_url": {
                    "type": "string",
                    "description": "Repository URL",
                },
                "bug_id": {
                    "type": "string",
                    "description": "Bug identifier",
                },
                "base_commit": {
                    "type": "string",
                    "description": "Base commit",
                },
                "test_command": {
                    "type": "string",
                },
                "model": {
                    "type": "string",
                },
                "num_samples": {
                    "type": "integer",
                    "description": "Number of patch samples",
                },
                "skip_localization": {
                    "type": "boolean",
                    "description": "Skip localization step",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="agentless_repair",
                description="Non-agentic repair (localize + generate + filter)",
                input_schema={"prompt": "string", "repo_url": "string"},
                tags={"code", "repair", "baseline"},
            ),
            ToolCapability(
                name="agentless_localize",
                description="Fault localization only",
                input_schema={"prompt": "string", "repo_url": "string"},
                tags={"code", "localization", "baseline"},
            ),
            ToolCapability(
                name="agentless_generate",
                description="Patch generation for known locations",
                input_schema={"prompt": "string"},
                tags={"code", "generation", "baseline"},
            ),
            ToolCapability(
                name="agentless_filter",
                description="Filter patch candidates",
                input_schema={},
                tags={"code", "filtering", "baseline"},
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
                    "Agentless is not installed",
                ),
            )

        operation = params.get("operation", "repair")
        cmd = self._build_command(params, context, operation)

        self._logger.debug("Running Agentless: %s", " ".join(cmd))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._al_config.workdir,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._al_config.timeout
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
                    f"Agentless exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        patches = self._extract_patches(stdout_text)
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={
                "output": stdout_text.strip(),
                "patches": patches,
                "operation": operation,
            },
            metadata={"return_code": proc.returncode},
        )

    def _build_command(
        self,
        params: Dict[str, Any],
        context: ToolContext,
        operation: str,
    ) -> List[str]:
        binary = shutil.which(self._al_config.binary)
        if binary:
            cmd = [binary]
        else:
            cmd = [self._al_config.python_bin, "-m", "agentless"]

        cmd.extend(["--action", operation])

        model = params.get("model") or self._al_config.model
        cmd.extend(["--model-name", model])

        repo = params.get("repo_url", "")
        if repo:
            cmd.extend(["--repo", repo])

        bug_id = params.get("bug_id", "")
        if bug_id:
            cmd.extend(["--bug-id", bug_id])

        base = params.get("base_commit", "")
        if base:
            cmd.extend(["--base-commit", base])

        test_cmd = params.get("test_command", "")
        if test_cmd:
            cmd.extend(["--test-command", test_cmd])

        num = params.get("num_samples") or self._al_config.num_samples
        cmd.extend(["--num-samples", str(num)])

        skip = params.get(
            "skip_localization", self._al_config.skip_localization
        )
        if skip:
            cmd.append("--skip-localization")

        cmd.extend(["--issue", params["prompt"]])
        return cmd

    def _extract_patches(self, output: str) -> List[Dict[str, str]]:
        patches: List[Dict[str, str]] = []
        lines = output.split("\n")
        current: Dict[str, str] = {"file": "", "diff": ""}
        in_diff = False
        for line in lines:
            if line.startswith("--- a/") or line.startswith("+++ b/"):
                if current.get("diff"):
                    patches.append(current)
                current = {
                    "file": line.split(" b/", 1)[-1] if " b/" in line else "",
                    "diff": line + "\n",
                }
                in_diff = True
            elif in_diff:
                current["diff"] += line + "\n"
        if current.get("diff"):
            patches.append(current)
        return patches

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        return base
