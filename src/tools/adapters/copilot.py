"""
GitHub Copilot adapter.

Wraps GitHub Copilot's API for code completion, chat, and suggestions.
Communicates with Copilot's REST API and the ``copilot`` CLI when available.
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
class CopilotConfig:
    """GitHub Copilot adapter configuration.

    Attributes:
        binary: Path to the ``copilot`` CLI (if installed).
        api_token: GitHub Copilot token (overrides auto-detection).
        api_base: Base URL for the Copilot API.
        model: Model to use (e.g. ``"gpt-4o"``).
        timeout: Request timeout.
        workspace: Default workspace for completions.
    """

    binary: str = "copilot"
    api_token: str = ""
    api_base: str = "https://copilot-proxy.githubusercontent.com"
    model: str = "gpt-4o"
    timeout: float = 30.0
    workspace: str = "."


class CopilotAdapter(BaseTool):
    """Adapter wrapping GitHub Copilot.

    Provides:

    * **complete** – code auto-completion at cursor position.
    * **chat** – conversational coding assistance.
    * **explain** – explain selected code.
    * **fix** – suggest fixes for code issues.
    * **test** – generate test cases.

    The adapter tries CLI-first, then falls back to the REST API.
    """

    def __init__(self, config: Optional[CopilotConfig] = None) -> None:
        self._copilot_config = config or CopilotConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="copilot",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._copilot_config.timeout,
            max_retries=1,
            permissions={"code_execute", "file_read"},
            tags={"coding", "completion", "github"},
            sandbox_enabled=True,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._copilot_config.binary)
        self._cli_available = binary_path is not None
        self._token = self._copilot_config.api_token or self._detect_token()
        if self._cli_available:
            self._logger.info("Copilot CLI found at %s", binary_path)
        if self._token:
            self._logger.info("Copilot token detected")
        else:
            self._logger.warning("No Copilot token found")

    def _detect_token(self) -> str:
        """Try to detect the Copilot token from common locations."""
        # check environment
        env_token = os.environ.get("COPILOT_TOKEN") or os.environ.get(
            "GITHUB_TOKEN"
        )
        if env_token:
            return env_token
        # check config file
        config_home = os.environ.get(
            "XDG_CONFIG_HOME", os.path.expanduser("~/.config")
        )
        token_path = os.path.join(config_home, "github-copilot", "token")
        if os.path.exists(token_path):
            with open(token_path) as f:
                return f.read().strip()
        return ""

    async def teardown(self) -> None:
        self._logger.debug("CopilotAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Code or instruction for Copilot",
                },
                "operation": {
                    "type": "string",
                    "enum": ["complete", "chat", "explain", "fix", "test"],
                    "default": "complete",
                },
                "language": {
                    "type": "string",
                    "description": "Programming language",
                },
                "file_path": {
                    "type": "string",
                    "description": "File path for context",
                },
                "cursor_position": {
                    "type": "object",
                    "properties": {
                        "line": {"type": "integer"},
                        "character": {"type": "integer"},
                    },
                    "description": "Cursor position for completions",
                },
                "selection": {
                    "type": "string",
                    "description": "Selected code for context",
                },
                "max_tokens": {
                    "type": "integer",
                    "default": 1024,
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="code_complete",
                description="AI code auto-completion",
                input_schema={"prompt": "string", "language": "string"},
                tags={"code", "completion", "github"},
            ),
            ToolCapability(
                name="code_chat",
                description="Conversational coding assistance",
                input_schema={"prompt": "string"},
                tags={"code", "chat", "github"},
            ),
            ToolCapability(
                name="code_explain",
                description="Explain selected code",
                input_schema={"prompt": "string", "selection": "string"},
                tags={"code", "education"},
            ),
            ToolCapability(
                name="code_fix",
                description="Suggest fixes for code issues",
                input_schema={"prompt": "string", "selection": "string"},
                tags={"code", "debugging"},
            ),
            ToolCapability(
                name="code_test",
                description="Generate test cases",
                input_schema={"prompt": "string", "file_path": "string"},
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
        if not self._token and not self._cli_available:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.CONFIGURATION_ERROR,
                    "No Copilot token or CLI available",
                ),
            )

        operation = params.get("operation", "complete")
        if self._cli_available:
            return await self._run_cli(operation, params, context)
        return await self._run_api(operation, params, context)

    async def _run_cli(
        self,
        operation: str,
        params: Dict[str, Any],
        context: ToolContext,
    ) -> ToolResult:
        cmd = [self._copilot_config.binary, operation, "--prompt", params["prompt"]]
        lang = params.get("language")
        if lang:
            cmd.extend(["--language", lang])
        fp = params.get("file_path")
        if fp:
            cmd.extend(["--file", fp])

        env = os.environ.copy()
        if self._token:
            env["COPILOT_TOKEN"] = self._token

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace,
                env=env,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._copilot_config.timeout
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
                    f"Copilot CLI exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:1000]},
                ),
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=stdout_text.strip(),
            metadata={"operation": operation, "via": "cli"},
        )

    async def _run_api(
        self,
        operation: str,
        params: Dict[str, Any],
        context: ToolContext,
    ) -> ToolResult:
        """Use the Copilot REST API for operations."""
        import aiohttp

        endpoint = self._copilot_config.api_base
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Content-Type": "application/json",
        }
        payload = {
            "prompt": params["prompt"],
            "model": self._copilot_config.model,
            "max_tokens": params.get("max_tokens", 1024),
        }
        lang = params.get("language")
        if lang:
            payload["language"] = lang

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{endpoint}/v1/copilot/{operation}",
                    headers=headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(
                        total=self._copilot_config.timeout
                    ),
                ) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        return ToolResult(
                            status=ResultStatus.FAILURE,
                            error=ToolError(
                                ToolErrorCode.NETWORK_ERROR,
                                f"Copilot API returned {resp.status}",
                                details={"response": body[:1000]},
                            ),
                        )
                    data = await resp.json()
                    return ToolResult(
                        status=ResultStatus.SUCCESS,
                        data=data,
                        metadata={"operation": operation, "via": "api"},
                    )
        except aiohttp.ClientError as exc:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NETWORK_ERROR,
                    str(exc),
                    cause=exc,
                ),
            )

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["cli_available"] = getattr(self, "_cli_available", False)
        base["token_available"] = bool(getattr(self, "_token", ""))
        return base
