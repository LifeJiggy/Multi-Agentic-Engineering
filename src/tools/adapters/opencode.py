"""
OpenCode (multi-model CLI) adapter.

Wraps the ``mimo`` / OpenCode CLI which supports multiple LLM providers
(Anthropic, OpenAI, Google, etc.) through a single interface.  The adapter
exposes provider-agnostic code generation, editing, and review capabilities.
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
class OpenCodeConfig:
    """OpenCode CLI adapter configuration.

    Attributes:
        binary: Path to the ``mimo`` or ``opencode`` binary.
        provider: LLM provider name (``"anthropic"``, ``"openai"``, etc.).
        model: Model identifier for the chosen provider.
        timeout: Default command timeout.
        workdir: Working directory.
        env: Extra environment variables.
        features: Enabled feature flags.
    """

    binary: str = "mimo"
    provider: str = "anthropic"
    model: str = "mimo-auto"
    timeout: float = 120.0
    workdir: str = "."
    env: Dict[str, str] = field(default_factory=dict)
    features: Dict[str, bool] = field(default_factory=dict)


class OpenCodeAdapter(BaseTool):
    """Adapter wrapping the OpenCode / MiMo CLI.

    Supports:

    * **single** – single-prompt execution (print mode).
    * **interactive** – REPL session via stdin pipe.
    * **batch** – sequential multi-prompt execution.

    Capabilities are dynamically derived from the configured provider.
    """

    def __init__(self, config: Optional[OpenCodeConfig] = None) -> None:
        self._oc_config = config or OpenCodeConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="opencode",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._oc_config.timeout,
            max_retries=1,
            permissions={"code_execute", "file_read", "file_write"},
            tags={"coding", "cli", "multi-model"},
            sandbox_enabled=True,
            config={
                "binary": self._oc_config.binary,
                "provider": self._oc_config.provider,
                "model": self._oc_config.model,
            },
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._oc_config.binary)
        self._available = binary_path is not None
        if not self._available:
            self._logger.warning(
                "OpenCode binary '%s' not found on PATH",
                self._oc_config.binary,
            )
        else:
            self._logger.info("OpenCode binary found at %s", binary_path)

    async def teardown(self) -> None:
        self._logger.debug("OpenCodeAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Instruction for the agent",
                },
                "mode": {
                    "type": "string",
                    "enum": ["single", "interactive", "batch"],
                    "default": "single",
                },
                "provider": {
                    "type": "string",
                    "description": "Override LLM provider",
                },
                "model": {
                    "type": "string",
                    "description": "Override model",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Files to include",
                },
                "prompts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Multiple prompts for batch mode",
                },
                "features": {
                    "type": "object",
                    "description": "Feature flags override",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        caps = [
            ToolCapability(
                name="code_generate",
                description="Generate code via multi-model CLI",
                input_schema={"prompt": "string"},
                tags={"code", "generation"},
            ),
            ToolCapability(
                name="code_edit",
                description="Edit code with LLM assistance",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "editing"},
            ),
            ToolCapability(
                name="code_review",
                description="Review code for quality and issues",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "review"},
            ),
            ToolCapability(
                name="code_explain",
                description="Explain code behavior and logic",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "education"},
            ),
        ]
        return caps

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
        mode = params.get("mode", "single")
        if mode == "single":
            return await self._run_single(params, context)
        elif mode == "interactive":
            return await self._run_interactive(params, context)
        elif mode == "batch":
            return await self._run_batch(params, context)
        else:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.UNSUPPORTED_OPERATION,
                    f"Mode '{mode}' not supported",
                ),
            )

    async def _run_single(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        cmd = self._build_command(params, context)
        env = os.environ.copy()
        env.update(self._oc_config.env)

        self._logger.debug("Running opencode: %s", " ".join(cmd))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._oc_config.workdir,
                env=env,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._oc_config.timeout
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
                    f"OpenCode exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=stdout_text.strip(),
            metadata={
                "return_code": proc.returncode,
                "provider": params.get("provider", self._oc_config.provider),
                "model": params.get("model", self._oc_config.model),
            },
        )

    async def _run_interactive(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        cmd = [self._oc_config.binary]
        env = os.environ.copy()
        env.update(self._oc_config.env)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._oc_config.workdir,
                env=env,
            )
            prompt_data = params["prompt"].encode() + b"\n"
            proc.stdin.write(prompt_data)  # type: ignore
            await proc.stdin.drain()  # type: ignore
            proc.stdin.close()  # type: ignore

            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._oc_config.timeout
            )
            return ToolResult(
                status=ResultStatus.SUCCESS,
                data=stdout.decode(errors="replace"),
                metadata={"mode": "interactive"},
            )
        except asyncio.TimeoutError:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolTimeoutError(),
            )

    async def _run_batch(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        prompts = params.get("prompts", [])
        results: List[Dict[str, Any]] = []

        for i, prompt in enumerate(prompts):
            sub_params = {**params, "prompt": prompt, "mode": "single"}
            result = await self._run_single(sub_params, context)
            results.append(
                {
                    "index": i,
                    "prompt": prompt,
                    "status": result.status.value,
                    "data": result.data,
                }
            )

        all_ok = all(r["status"] == "success" for r in results)
        return ToolResult(
            status=ResultStatus.SUCCESS if all_ok else ResultStatus.PARTIAL,
            data=results,
            metadata={"batch_size": len(prompts)},
        )

    # ---- command builder ----

    def _build_command(
        self, params: Dict[str, Any], context: ToolContext
    ) -> List[str]:
        cmd = [self._oc_config.binary]

        provider = params.get("provider") or self._oc_config.provider
        model = params.get("model") or self._oc_config.model

        cmd.extend(["-p", params["prompt"]])

        return cmd

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        base["config"] = {
            "binary": self._oc_config.binary,
            "provider": self._oc_config.provider,
            "model": self._oc_config.model,
        }
        return base
