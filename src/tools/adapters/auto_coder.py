"""
AutoCodeRover (program repair) adapter.

Wraps AutoCodeRover for automated program repair and fault localization.
AutoCodeRover uses spectrum-based fault localization and LLM-driven
patch generation to automatically fix bugs in Java and Python projects.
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
class AutoCodeRoverConfig:
    """AutoCodeRover adapter configuration.

    Attributes:
        binary: Path to the ``autocoderover`` binary or script.
        python_bin: Python interpreter.
        model: LLM model for patch generation.
        timeout: Execution timeout.
        workdir: Working directory.
        max_candidates: Max patch candidates to evaluate.
        test_timeout: Timeout for running test suites.
    """

    binary: str = "autocoderover"
    python_bin: str = "python"
    model: str = "claude-sonnet-4-20250514"
    timeout: float = 600.0
    workdir: str = "."
    max_candidates: int = 20
    test_timeout: float = 120.0


class AutoCodeRoverAdapter(BaseTool):
    """Adapter wrapping AutoCodeRover for automated program repair.

    Provides:

    * **localize** – fault localization (find buggy files).
    * **repair** – generate and validate patches.
    * **analyze** – static analysis for potential bugs.

    AutoCodeRover uses test information to guide patch generation.
    """

    def __init__(self, config: Optional[AutoCodeRoverConfig] = None) -> None:
        self._acr_config = config or AutoCodeRoverConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="autocoderover",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._acr_config.timeout,
            max_retries=0,
            permissions={"code_execute", "file_read", "file_write", "git"},
            tags={"coding", "repair", "research"},
            sandbox_enabled=False,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._acr_config.binary)
        self._available = binary_path is not None
        if not self._available:
            # try python -m
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._acr_config.python_bin,
                    "-m",
                    "autocoderover",
                    "--help",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                await asyncio.wait_for(proc.communicate(), timeout=10)
                self._available = proc.returncode == 0
            except Exception:
                pass

        if self._available:
            self._logger.info("AutoCodeRover is available")
        else:
            self._logger.warning("AutoCodeRover not found")

    async def teardown(self) -> None:
        self._logger.debug("AutoCodeRoverAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Bug description or issue text",
                },
                "operation": {
                    "type": "string",
                    "enum": ["localize", "repair", "analyze"],
                    "default": "repair",
                },
                "repo_url": {
                    "type": "string",
                    "description": "Repository URL",
                },
                "bug_id": {
                    "type": "string",
                    "description": "Bug/issue identifier",
                },
                "base_commit": {
                    "type": "string",
                    "description": "Base commit to patch from",
                },
                "test_command": {
                    "type": "string",
                    "description": "Command to run tests",
                },
                "model": {
                    "type": "string",
                    "description": "Override model",
                },
                "max_candidates": {
                    "type": "integer",
                    "description": "Max patch candidates",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="fault_localize",
                description="Localize faults in source code",
                input_schema={"prompt": "string", "repo_url": "string"},
                tags={"code", "repair", "localization"},
            ),
            ToolCapability(
                name="auto_repair",
                description="Automatically generate and validate patches",
                input_schema={"prompt": "string", "repo_url": "string"},
                tags={"code", "repair"},
            ),
            ToolCapability(
                name="code_analyze",
                description="Static analysis for potential bugs",
                input_schema={"prompt": "string"},
                tags={"code", "analysis"},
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
                    "AutoCodeRover is not installed",
                ),
            )

        operation = params.get("operation", "repair")
        cmd = self._build_command(params, context, operation)

        self._logger.debug("Running AutoCodeRover: %s", " ".join(cmd))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._acr_config.workdir,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._acr_config.timeout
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
                    f"AutoCodeRover exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        patch = self._extract_patches(stdout_text)
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={
                "output": stdout_text.strip(),
                "patches": patch,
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
        binary = shutil.which(self._acr_config.binary)
        if binary:
            cmd = [binary]
        else:
            cmd = [self._acr_config.python_bin, "-m", "autocoderover"]

        cmd.extend(["--mode", operation])

        model = params.get("model") or self._acr_config.model
        cmd.extend(["--model", model])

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

        max_c = params.get("max_candidates") or self._acr_config.max_candidates
        cmd.extend(["--max-candidates", str(max_c)])

        cmd.extend(["--issue", params["prompt"]])
        return cmd

    def _extract_patches(self, output: str) -> List[Dict[str, str]]:
        """Extract patches from the output."""
        patches: List[Dict[str, str]] = []
        lines = output.split("\n")
        current_patch: Dict[str, str] = {"file": "", "diff": ""}
        in_diff = False
        for line in lines:
            if line.startswith("--- a/") or line.startswith("+++ b/"):
                if current_patch.get("diff"):
                    patches.append(current_patch)
                current_patch = {
                    "file": line.split(" b/", 1)[-1] if " b/" in line else "",
                    "diff": line + "\n",
                }
                in_diff = True
            elif in_diff:
                current_patch["diff"] += line + "\n"
        if current_patch.get("diff"):
            patches.append(current_patch)
        return patches

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        return base
