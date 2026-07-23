"""
OpenAI Codex CLI adapter.

Wraps the ``codex`` CLI for headless and interactive code generation,
autonomous coding tasks, and scriptable batch runs.  Supports both the
``codex exec`` headless mode and the interactive TUI mode.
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
class CodexConfig:
    """Codex CLI adapter configuration.

    Attributes:
        binary: Path to the ``codex`` binary.
        model: Model name (e.g. ``"o4-mini"``).
        approval_mode: ``"suggest"``, ``"auto-edit"``, or ``"full-auto"``.
        timeout: Default command timeout.
        workdir: Working directory.
        env: Extra environment variables.
    """

    binary: str = "codex"
    model: str = "o4-mini"
    approval_mode: str = "full-auto"
    timeout: float = 120.0
    workdir: str = "."
    env: Dict[str, str] = field(default_factory=dict)


class CodexAdapter(BaseTool):
    """Adapter wrapping the OpenAI Codex CLI.

    Supports three execution patterns:

    * **exec** – non-interactive single-shot via ``codex exec``.
    * **interactive** – long-running session via ``codex`` TUI piped to stdin.
    * **batch** – sequential multi-prompt execution.

    Declares capabilities for code generation, refactoring, debugging, and
    documentation.
    """

    def __init__(self, config: Optional[CodexConfig] = None) -> None:
        self._codex_config = config or CodexConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="codex",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._codex_config.timeout,
            max_retries=1,
            permissions={"code_execute", "file_read", "file_write"},
            tags={"coding", "cli", "openai"},
            sandbox_enabled=True,
            config={
                "binary": self._codex_config.binary,
                "model": self._codex_config.model,
                "approval_mode": self._codex_config.approval_mode,
            },
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._codex_config.binary)
        self._available = binary_path is not None
        if not self._available:
            self._logger.warning(
                "Codex binary '%s' not found on PATH",
                self._codex_config.binary,
            )
        else:
            self._logger.info("Codex binary found at %s", binary_path)
            try:
                proc = await asyncio.create_subprocess_exec(
                    self._codex_config.binary,
                    "--version",
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=10)
                self._config.config["cli_version"] = stdout.decode().strip()
            except Exception:
                pass

    async def teardown(self) -> None:
        self._logger.debug("CodexAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Instruction for the Codex agent",
                },
                "mode": {
                    "type": "string",
                    "enum": ["exec", "interactive", "batch"],
                    "default": "exec",
                },
                "model": {
                    "type": "string",
                    "description": "Override model",
                },
                "approval_mode": {
                    "type": "string",
                    "enum": ["suggest", "auto-edit", "full-auto"],
                    "description": "Override approval mode",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Files to include in context",
                },
                "prompts": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Multiple prompts for batch mode",
                },
                "sandbox": {
                    "type": "string",
                    "enum": ["default", "permissive", "none"],
                    "default": "default",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="code_generate",
                description="Generate code via OpenAI Codex",
                input_schema={"prompt": "string"},
                tags={"code", "generation"},
            ),
            ToolCapability(
                name="code_refactor",
                description="Refactor code with Codex intelligence",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "refactoring"},
            ),
            ToolCapability(
                name="code_debug",
                description="Debug code with Codex assistance",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "debugging"},
            ),
            ToolCapability(
                name="code_document",
                description="Generate documentation for code",
                input_schema={"prompt": "string", "files": "array"},
                tags={"code", "documentation"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        if not params.get("prompt", "").strip():
            raise ToolValidationError("Prompt must not be empty")
        mode = params.get("mode", "exec")
        if mode == "batch" and not params.get("prompts"):
            raise ToolValidationError(
                "Batch mode requires a 'prompts' array"
            )
        return params

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        mode = params.get("mode", "exec")
        if mode == "exec":
            return await self._execute_exec(params, context)
        elif mode == "interactive":
            return await self._execute_interactive(params, context)
        elif mode == "batch":
            return await self._execute_batch(params, context)
        else:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.UNSUPPORTED_OPERATION,
                    f"Mode '{mode}' not supported",
                ),
            )

    async def _execute_exec(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        cmd = self._build_exec_command(params, context)
        env = os.environ.copy()
        env.update(self._codex_config.env)

        self._logger.debug("Running codex exec: %s", " ".join(cmd))

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._codex_config.workdir,
                env=env,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._codex_config.timeout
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
                    f"Codex exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=self._parse_output(stdout_text),
            metadata={
                "return_code": proc.returncode,
                "stderr": stderr_text[:500] if stderr_text else "",
            },
        )

    async def _execute_interactive(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        cmd = [self._codex_config.binary]
        env = os.environ.copy()
        env.update(self._codex_config.env)

        model = params.get("model") or self._codex_config.model
        if model:
            cmd.extend(["--model", model])

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._codex_config.workdir,
                env=env,
            )
            prompt_data = params["prompt"].encode() + b"\n"
            proc.stdin.write(prompt_data)  # type: ignore
            await proc.stdin.drain()  # type: ignore
            proc.stdin.close()  # type: ignore

            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._codex_config.timeout
            )
            return ToolResult(
                status=ResultStatus.SUCCESS,
                data=stdout.decode(errors="replace"),
                metadata={"mode": "interactive", "return_code": proc.returncode},
            )
        except asyncio.TimeoutError:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolTimeoutError(),
            )

    async def _execute_batch(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        prompts = params.get("prompts", [])
        results: List[Dict[str, Any]] = []

        for i, prompt in enumerate(prompts):
            sub_params = {**params, "prompt": prompt, "mode": "exec"}
            result = await self._execute_exec(sub_params, context)
            results.append(
                {
                    "index": i,
                    "prompt": prompt,
                    "status": result.status.value,
                    "data": result.data,
                    "error": result.error.to_dict() if result.error else None,
                }
            )

        all_success = all(r["status"] == "success" for r in results)
        return ToolResult(
            status=ResultStatus.SUCCESS if all_success else ResultStatus.PARTIAL,
            data=results,
            metadata={"batch_size": len(prompts)},
        )

    # ---- command builder ----

    def _build_exec_command(
        self, params: Dict[str, Any], context: ToolContext
    ) -> List[str]:
        cmd = [self._codex_config.binary, "exec"]

        model = params.get("model") or self._codex_config.model
        if model:
            cmd.extend(["--model", model])

        approval = params.get("approval_mode") or self._codex_config.approval_mode
        cmd.extend(["--approval-mode", approval])

        sandbox = params.get("sandbox", "default")
        cmd.extend(["--sandbox", sandbox])

        cmd.extend(["--quiet"])

        files = params.get("files", [])
        prompt = params["prompt"]
        if files:
            file_ctx = "\n".join(f"File: {f}" for f in files)
            prompt = f"{file_ctx}\n\n{prompt}"

        cmd.extend(["--", prompt])
        return cmd

    # ---- output ----

    def _parse_output(self, raw: str) -> Any:
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return raw.strip()

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        base["config"] = {
            "binary": self._codex_config.binary,
            "model": self._codex_config.model,
            "approval_mode": self._codex_config.approval_mode,
        }
        return base
