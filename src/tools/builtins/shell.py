"""
Shell execution tool with sandboxing.

Provides controlled shell command execution with timeout enforcement,
output capture, working directory control, and sandbox restrictions.
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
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
    ToolSandboxViolation,
    ToolValidationError,
)

logger = logging.getLogger(__name__)


class ShellTool(BaseTool):
    """Tool for executing shell commands with sandboxing and output capture.

    Provides:

    * **exec** – execute a single command.
    * **pipe** – execute a pipeline of commands.
    * **script** – execute a shell script.
    * **check** – check if a command is available.

    Features:
    * Timeout enforcement (kills process on expiry).
    * Output capture (stdout + stderr).
    * Working directory control.
    * Environment variable injection.
    * Command blocklist for dangerous operations.
    * Platform-aware shell selection (bash on Unix, cmd on Windows).
    """

    # dangerous commands that should never run unsupervised
    _BLOCKED_COMMANDS: Set[str] = {
        "rm -rf /",
        "mkfs",
        "dd if=/dev/zero",
        ":(){ :|:& };:",
        "chmod -R 777 /",
        "> /dev/sda",
    }

    def __init__(
        self,
        *,
        allowed_commands: Optional[List[str]] = None,
        blocked_commands: Optional[List[str]] = None,
        max_output_bytes: int = 1024 * 1024,
        default_shell: Optional[str] = None,
    ) -> None:
        self._allowed_commands = allowed_commands  # None = all allowed
        self._extra_blocked = blocked_commands or []
        self._max_output_bytes = max_output_bytes
        self._default_shell = default_shell or self._detect_shell()
        super().__init__(config=ToolConfig(
            name="shell",
            version="1.0.0",
            enabled=True,
            timeout_seconds=30.0,
            max_retries=0,
            permissions={"shell_execute"},
            tags={"shell", "execution"},
            sandbox_enabled=True,
        ))

    @staticmethod
    def _detect_shell() -> str:
        if platform.system() == "Windows":
            return "powershell"
        return os.environ.get("SHELL", "/bin/bash")

    # ---- schema ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "operation": {
                    "type": "string",
                    "enum": ["exec", "pipe", "script", "check"],
                    "default": "exec",
                },
                "command": {
                    "type": "string",
                    "description": "Shell command to execute",
                },
                "commands": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Commands for pipe operation",
                },
                "script": {
                    "type": "string",
                    "description": "Shell script content",
                },
                "timeout": {
                    "type": "number",
                    "default": 30.0,
                    "description": "Timeout in seconds",
                },
                "cwd": {
                    "type": "string",
                    "description": "Working directory",
                },
                "env": {
                    "type": "object",
                    "description": "Extra environment variables",
                },
                "capture_output": {
                    "type": "boolean",
                    "default": True,
                },
                "shell": {
                    "type": "string",
                    "description": "Shell to use (bash, sh, powershell, etc.)",
                },
            },
            "required": ["command"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="shell_exec",
                description="Execute a shell command",
                input_schema={"command": "string"},
                tags={"shell", "execution"},
            ),
            ToolCapability(
                name="shell_pipe",
                description="Execute a command pipeline",
                input_schema={"commands": "array"},
                tags={"shell", "pipeline"},
            ),
            ToolCapability(
                name="shell_script",
                description="Execute a shell script",
                input_schema={"script": "string"},
                tags={"shell", "script"},
            ),
            ToolCapability(
                name="shell_check",
                description="Check if a command is available",
                input_schema={"command": "string"},
                tags={"shell", "check"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        operation = params.get("operation", "exec")

        if operation == "exec" and not params.get("command"):
            raise ToolValidationError("Exec requires a 'command'")
        if operation == "pipe" and not params.get("commands"):
            raise ToolValidationError("Pipe requires 'commands' array")
        if operation == "script" and not params.get("script"):
            raise ToolValidationError("Script requires 'script' content")

        # check blocklist
        command = params.get("command", "")
        all_blocked = self._BLOCKED_COMMANDS | set(self._extra_blocked)
        for blocked in all_blocked:
            if blocked in command:
                raise ToolSandboxViolation(
                    f"Command contains blocked pattern: '{blocked}'",
                    violation_type="blocked_command",
                )

        return params

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        operation = params.get("operation", "exec")
        timeout = params.get("timeout", self._config.timeout_seconds)
        cwd = params.get("cwd") or context.workspace
        env_extra = params.get("env", {})
        shell = params.get("shell") or self._default_shell

        dispatch = {
            "exec": self._op_exec,
            "pipe": self._op_pipe,
            "script": self._op_script,
            "check": self._op_check,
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

        try:
            return await handler(
                params, context, timeout, cwd, env_extra, shell
            )
        except asyncio.TimeoutError:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.TIMEOUT,
                    f"Command timed out after {timeout}s",
                    details={"timeout_seconds": timeout},
                    recoverable=True,
                ),
            )

    async def _op_exec(
        self,
        params: Dict[str, Any],
        context: ToolContext,
        timeout: float,
        cwd: str,
        env_extra: Dict[str, str],
        shell: str,
    ) -> ToolResult:
        command = params["command"]
        env = os.environ.copy()
        env.update(env_extra)

        is_windows = platform.system() == "Windows"
        use_shell = True

        # On Windows, always use cmd.exe via shell=True; do not set executable
        # (Windows create_subprocess_shell does not support the executable kwarg
        # the same way Unix does).  On Unix, pass the shell binary.
        self._logger.debug("Executing: %s (shell=%s, cwd=%s)", command, shell, cwd)

        if is_windows:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
                shell=True,
            )
        else:
            proc = await asyncio.create_subprocess_shell(
                command,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=cwd,
                env=env,
                shell=True,
                executable=shell if shell not in ("cmd",) else None,
            )

        try:
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=timeout
            )
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise

        stdout_text = stdout.decode(errors="replace")
        stderr_text = stderr.decode(errors="replace")

        # trim output
        if len(stdout_text.encode()) > self._max_output_bytes:
            stdout_text = stdout_text[: self._max_output_bytes] + "\n... [truncated]"
        if len(stderr_text.encode()) > self._max_output_bytes:
            stderr_text = stderr_text[: self._max_output_bytes] + "\n... [truncated]"

        data: Dict[str, Any] = {
            "stdout": stdout_text,
            "stderr": stderr_text,
            "return_code": proc.returncode,
            "command": command,
        }

        status = (
            ResultStatus.SUCCESS
            if proc.returncode == 0
            else ResultStatus.FAILURE
        )
        error = None
        if proc.returncode != 0:
            error = ToolError(
                ToolErrorCode.EXECUTION_ERROR,
                f"Command exited with code {proc.returncode}",
                details={"return_code": proc.returncode, "stderr": stderr_text[:500]},
            )

        return ToolResult(
            status=status,
            data=data,
            error=error,
            metadata={"return_code": proc.returncode},
        )

    async def _op_pipe(
        self,
        params: Dict[str, Any],
        context: ToolContext,
        timeout: float,
        cwd: str,
        env_extra: Dict[str, str],
        shell: str,
    ) -> ToolResult:
        commands = params["commands"]
        pipeline = " | ".join(commands)
        sub_params = {**params, "command": pipeline, "operation": "exec"}
        return await self._op_exec(sub_params, context, timeout, cwd, env_extra, shell)

    async def _op_script(
        self,
        params: Dict[str, Any],
        context: ToolContext,
        timeout: float,
        cwd: str,
        env_extra: Dict[str, str],
        shell: str,
    ) -> ToolResult:
        script_content = params["script"]
        is_windows = platform.system() == "Windows"

        # write script to temp file
        suffix = ".sh" if shell in ("bash", "sh") else ".ps1"
        fd, script_path = tempfile.mkstemp(suffix=suffix, prefix="agent_script_")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(script_content)

            if not is_windows:
                os.chmod(script_path, 0o755)

            env = os.environ.copy()
            env.update(env_extra)

            if is_windows:
                # On Windows, use cmd /c to run the script
                proc = await asyncio.create_subprocess_shell(
                    f'"{shell}" "{script_path}"',
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=cwd,
                    env=env,
                    shell=True,
                )
            else:
                proc = await asyncio.create_subprocess_exec(
                    shell,
                    script_path,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    cwd=cwd,
                    env=env,
                )

            try:
                stdout, stderr = await asyncio.wait_for(
                    proc.communicate(), timeout=timeout
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                raise

            stdout_text = stdout.decode(errors="replace")
            stderr_text = stderr.decode(errors="replace")

            return ToolResult(
                status=(
                    ResultStatus.SUCCESS
                    if proc.returncode == 0
                    else ResultStatus.FAILURE
                ),
                data={
                    "stdout": stdout_text,
                    "stderr": stderr_text,
                    "return_code": proc.returncode,
                    "script_path": script_path,
                },
                metadata={"return_code": proc.returncode},
            )
        finally:
            try:
                os.unlink(script_path)
            except OSError:
                pass

    async def _op_check(
        self,
        params: Dict[str, Any],
        context: ToolContext,
        timeout: float,
        cwd: str,
        env_extra: Dict[str, str],
        shell: str,
    ) -> ToolResult:
        command = params["command"]
        # just check if the command exists
        found = shutil.which(command) is not None
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"command": command, "available": found},
        )

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["shell"] = self._default_shell
        base["platform"] = platform.system()
        return base
