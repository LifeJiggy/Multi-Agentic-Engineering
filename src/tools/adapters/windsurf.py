"""
Windsurf (Codeium IDE) adapter.

Wraps the Windsurf IDE / Codeium CLI for AI-powered code completion,
editing, and chat.  Windsurf is Codeium's full IDE offering with
agentic capabilities including Cascade for multi-step workflows.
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
class WindsurfConfig:
    """Windsurf adapter configuration.

    Attributes:
        binary: Path to the ``windsurf`` CLI.
        api_key: Codeium API key.
        api_base: API base URL.
        model: Model identifier.
        timeout: Command timeout.
        workdir: Working directory.
        cascade_enabled: Enable Cascade multi-step agent mode.
    """

    binary: str = "windsurf"
    api_key: str = ""
    api_base: str = "https://api.codeium.com"
    model: str = ""
    timeout: float = 60.0
    workdir: str = "."
    cascade_enabled: bool = True


class WindsurfAdapter(BaseTool):
    """Adapter wrapping Windsurf / Codeium capabilities.

    Provides:

    * **autocomplete** – code completion.
    * **chat** – conversational assistance.
    * **edit** – inline editing.
    * **cascade** – multi-step agentic workflows.
    * **search** – codebase search.

    Falls back to the Codeium API when the CLI is unavailable.
    """

    def __init__(self, config: Optional[WindsurfConfig] = None) -> None:
        self._ws_config = config or WindsurfConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="windsurf",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._ws_config.timeout,
            max_retries=1,
            permissions={"code_execute", "file_read"},
            tags={"coding", "ide", "codeium"},
            sandbox_enabled=True,
        )

    # ---- lifecycle ----

    async def setup(self) -> None:
        binary_path = shutil.which(self._ws_config.binary)
        self._available = binary_path is not None
        if not self._available:
            self._logger.warning("Windsurf binary not found on PATH")
        else:
            self._logger.info("Windsurf found at %s", binary_path)

    async def teardown(self) -> None:
        self._logger.debug("WindsurfAdapter teardown")

    # ---- schema & capabilities ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "prompt": {
                    "type": "string",
                    "description": "Instruction or question",
                },
                "operation": {
                    "type": "string",
                    "enum": ["autocomplete", "chat", "edit", "cascade", "search"],
                    "default": "chat",
                },
                "files": {
                    "type": "array",
                    "items": {"type": "string"},
                },
                "language": {
                    "type": "string",
                },
                "cascade_steps": {
                    "type": "integer",
                    "description": "Max steps for Cascade agent",
                    "default": 10,
                },
                "context": {
                    "type": "string",
                },
            },
            "required": ["prompt"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="code_autocomplete",
                description="Codeium code completion",
                input_schema={"prompt": "string"},
                tags={"code", "completion"},
            ),
            ToolCapability(
                name="code_chat",
                description="Windsurf chat assistant",
                input_schema={"prompt": "string"},
                tags={"code", "chat"},
            ),
            ToolCapability(
                name="code_cascade",
                description="Multi-step agentic workflows via Cascade",
                input_schema={"prompt": "string"},
                tags={"code", "agentic"},
            ),
            ToolCapability(
                name="code_search",
                description="Semantic code search",
                input_schema={"prompt": "string"},
                tags={"code", "search"},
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
            return await self._run_api(params, context)
        return await self._run_cli(params, context)

    async def _run_cli(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        operation = params.get("operation", "chat")
        cmd = [
            self._ws_config.binary,
            operation,
            "--prompt",
            params["prompt"],
        ]
        lang = params.get("language")
        if lang:
            cmd.extend(["--language", lang])

        if operation == "cascade":
            cmd.extend(["--max-steps", str(params.get("cascade_steps", 10))])

        env = os.environ.copy()
        if self._ws_config.api_key:
            env["CODEIUM_API_KEY"] = self._ws_config.api_key

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=context.workspace or self._ws_config.workdir,
                env=env,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(), timeout=self._ws_config.timeout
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
                    f"Windsurf exited with code {proc.returncode}",
                    details={"stderr": stderr_text[:2000]},
                ),
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data=stdout_text.strip(),
            metadata={"operation": operation},
        )

    async def _run_api(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        import aiohttp

        api_key = self._ws_config.api_key or os.environ.get("CODEIUM_API_KEY", "")
        if not api_key:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.CONFIGURATION_ERROR,
                    "No API key available for Windsurf/Codeium",
                ),
            )

        operation = params.get("operation", "chat")
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "prompt": params["prompt"],
            "operation": operation,
        }
        files = params.get("files")
        if files:
            payload["files"] = files

        try:
            async with aiohttp.ClientSession() as session:
                url = f"{self._ws_config.api_base}/v1/{operation}"
                async with session.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=aiohttp.ClientTimeout(total=self._ws_config.timeout),
                ) as resp:
                    if resp.status != 200:
                        body = await resp.text()
                        return ToolResult(
                            status=ResultStatus.FAILURE,
                            error=ToolError(
                                ToolErrorCode.NETWORK_ERROR,
                                f"Codeium API returned {resp.status}",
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
                    ToolErrorCode.NETWORK_ERROR, str(exc), cause=exc
                ),
            )

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["available"] = getattr(self, "_available", False)
        return base
