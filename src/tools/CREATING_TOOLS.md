# Creating Custom Tools

This guide walks through creating a new tool that integrates with the Multi-Agent Engineering System's tool layer.

## Tool Creation Process

```mermaid
flowchart TD
    Start["Start: New Tool Needed"]
    Define["1. Define Requirements\n- What capability does it provide?\n- What inputs/outputs?\n- What permissions needed?"]
    Config["2. Create Config Dataclass\nXxxConfig(BaseModel)"]
    Implement["3. Subclass BaseTool\nXxxAdapter(BaseTool)"]
    Execute["4. Implement _execute()\nCore logic here"]
    Schema["5. Implement get_schema()\nJSON Schema for inputs"]
    Caps["6. Implement get_capabilities()\nFor registry discovery"]
    Health["7. Implement health_check()\nDependency verification"]
    Test["8. Write Tests\nUnit + integration"]
    Register["9. Register with Registry\nor Executor"]
    Publish["10. Add to module exports\nadapters/__init__.py"]
    Done["Tool Ready"]

    Start --> Define
    Define --> Config
    Config --> Implement
    Implement --> Execute
    Execute --> Schema
    Schema --> Caps
    Caps --> Health
    Health --> Test
    Test -->|"passes"| Register
    Test -->|"fails"| Implement
    Register --> Publish
    Publish --> Done
```

## Tool Interface Requirements

Every custom tool **must** implement:

```mermaid
classDiagram
    class RequiredMethods {
        <<must implement>>
        _execute(params, context) ToolResult
        get_schema() dict
    }

    class OptionalMethods {
        <<may override>>
        validate_input(params) dict
        get_capabilities() List~ToolCapability~
        health_check() dict
        setup() void
        teardown() void
        get_config() ToolConfig
    }

    class InheritedMethods {
        <<do not override>>
        execute(params, context) ToolResult
    }

    RequiredMethods --> InheritedMethods
    OptionalMethods --> InheritedMethods
```

### Minimum Viable Tool

```python
from src.tools.base import (
    BaseTool, ToolConfig, ToolContext, ToolResult, ResultStatus
)

class MyTool(BaseTool):
    @staticmethod
    def _default_config() -> ToolConfig:
        return ToolConfig(name="my_tool", version="0.1.0")

    async def _execute(self, params: dict, context: ToolContext) -> ToolResult:
        # Your logic here
        return ToolResult(status=ResultStatus.SUCCESS, data={"result": "ok"})

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "input": {"type": "string", "description": "Input data"}
            },
            "required": ["input"],
        }
```

## Complete Tool Example

### 1. Define the Config

```python
from dataclasses import dataclass, field
from typing import Dict, Optional

@dataclass
class MyToolConfig:
    """Configuration for MyTool.

    Attributes:
        api_key: API key for external service.
        base_url: Base URL of the API.
        timeout: Request timeout in seconds.
        max_retries: Number of retries on failure.
        extra_headers: Additional HTTP headers.
    """
    api_key: str = ""
    base_url: str = "https://api.example.com"
    timeout: float = 30.0
    max_retries: int = 3
    extra_headers: Dict[str, str] = field(default_factory=dict)
```

### 2. Implement the Adapter

```python
import asyncio
import json
import logging
from typing import Any, Dict, List, Optional

from src.tools.base import (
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


class MyToolAdapter(BaseTool):
    """Adapter wrapping MyTool's API for code operations.

    Provides:
    * **generate** – generate code from a prompt
    * **review** – review code for issues
    * **refactor** – suggest refactoring

    Auto-detects API availability during setup().
    """

    def __init__(self, config: Optional[MyToolConfig] = None) -> None:
        self._my_config = config or MyToolConfig()
        super().__init__(config=self._make_config())

    def _make_config(self) -> ToolConfig:
        return ToolConfig(
            name="my_tool",
            version="1.0.0",
            enabled=True,
            timeout_seconds=self._my_config.timeout,
            max_retries=self._my_config.max_retries,
            permissions={"api_access"},
            tags={"code_generation", "code_review", "external"},
            sandbox_enabled=True,
            config={
                "base_url": self._my_config.base_url,
                "timeout": self._my_config.timeout,
            },
        )

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="code_generate",
                description="Generate code from a natural language prompt",
                input_schema=self.get_schema(),
                tags={"code", "generation"},
            ),
            ToolCapability(
                name="code_review",
                description="Review code for bugs and improvements",
                input_schema=self.get_schema(),
                tags={"code", "review"},
            ),
            ToolCapability(
                name="code_refactor",
                description="Suggest refactoring for existing code",
                input_schema=self.get_schema(),
                tags={"code", "refactor"},
            ),
        ]

    def get_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["generate", "review", "refactor"],
                    "description": "Action to perform",
                },
                "prompt": {
                    "type": "string",
                    "description": "Natural language prompt",
                },
                "code": {
                    "type": "string",
                    "description": "Existing code (for review/refactor)",
                },
                "language": {
                    "type": "string",
                    "description": "Target language",
                    "default": "python",
                },
                "context": {
                    "type": "string",
                    "description": "Additional context",
                },
            },
            "required": ["action", "prompt"],
        }

    async def validate_input(self, params: dict) -> dict:
        params = await super().validate_input(params)
        action = params.get("action", "")
        if action in ("review", "refactor") and "code" not in params:
            raise ToolValidationError(
                f"Action '{action}' requires a 'code' parameter",
                field_errors={"code": "Required for review/refactor"},
            )
        return params

    async def setup(self) -> None:
        """Verify API connectivity."""
        self._logger.info("Setting up MyTool adapter")
        # Check API key is configured
        if not self._my_config.api_key:
            self._logger.warning("No API key configured — tool may fail")

    async def teardown(self) -> None:
        self._logger.info("Tearing down MyTool adapter")

    async def _execute(self, params: dict, context: ToolContext) -> ToolResult:
        action = params["action"]
        prompt = params["prompt"]
        language = params.get("language", "python")
        code = params.get("code", "")
        extra_ctx = params.get("context", "")

        self._logger.info("Executing action=%s language=%s", action, language)

        try:
            if action == "generate":
                result_data = await self._generate(prompt, language, extra_ctx)
            elif action == "review":
                result_data = await self._review(code, language, extra_ctx)
            elif action == "refactor":
                result_data = await self._refactor(code, prompt, language, extra_ctx)
            else:
                return ToolResult(
                    status=ResultStatus.FAILURE,
                    error=ToolError(
                        ToolErrorCode.UNSUPPORTED_OPERATION,
                        f"Unknown action: {action}",
                    ),
                    tool_name=self._config.name,
                )

            return ToolResult(
                status=ResultStatus.SUCCESS,
                data=result_data,
                tool_name=self._config.name,
                metadata={"action": action, "language": language},
            )
        except ToolError:
            raise
        except Exception as exc:
            raise ToolError(
                ToolErrorCode.INTERNAL_ERROR,
                f"MyTool {action} failed: {exc}",
                cause=exc,
            )

    async def _generate(self, prompt: str, language: str, context: str) -> dict:
        """Call the generate API endpoint."""
        payload = {
            "prompt": prompt,
            "language": language,
            "context": context,
        }
        return await self._api_call("/generate", payload)

    async def _review(self, code: str, language: str, context: str) -> dict:
        """Call the review API endpoint."""
        payload = {
            "code": code,
            "language": language,
            "context": context,
        }
        return await self._api_call("/review", payload)

    async def _refactor(
        self, code: str, prompt: str, language: str, context: str
    ) -> dict:
        """Call the refactor API endpoint."""
        payload = {
            "code": code,
            "prompt": prompt,
            "language": language,
            "context": context,
        }
        return await self._api_call("/refactor", payload)

    async def _api_call(self, endpoint: str, payload: dict) -> dict:
        """Make an HTTP call to the MyTool API."""
        import aiohttp

        url = f"{self._my_config.base_url}{endpoint}"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._my_config.api_key}",
            **self._my_config.extra_headers,
        }

        timeout = aiohttp.ClientTimeout(total=self._my_config.timeout)
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json=payload, headers=headers) as resp:
                if resp.status == 429:
                    retry_after = float(resp.headers.get("Retry-After", "5"))
                    raise ToolError(
                        ToolErrorCode.RATE_LIMITED,
                        "MyTool API rate limited",
                        recoverable=True,
                        details={"retry_after": retry_after},
                    )
                if resp.status >= 400:
                    body = await resp.text()
                    raise ToolError(
                        ToolErrorCode.NETWORK_ERROR,
                        f"MyTool API error {resp.status}: {body}",
                    )
                return await resp.json()

    async def health_check(self) -> dict:
        base = await super().health_check()
        base["binary_path"] = self._my_config.base_url
        base["api_key_configured"] = bool(self._my_config.api_key)
        return base
```

## Testing Tools

### Unit Test Pattern

```python
import pytest
import asyncio
from src.tools.base import ToolContext, ResultStatus

@pytest.fixture
def tool():
    return MyToolAdapter(MyToolConfig(api_key="test-key"))

@pytest.fixture
def context():
    return ToolContext(
        caller_id="test-agent",
        session_id="test-session",
        permissions={"api_access", "*"},
    )

@pytest.mark.asyncio
async def test_generate(tool, context):
    result = await tool.execute(
        {"action": "generate", "prompt": "Write a hello world function"},
        context,
    )
    assert result.status == ResultStatus.SUCCESS
    assert result.data is not None

@pytest.mark.asyncio
async def test_review_requires_code(tool, context):
    result = await tool.execute(
        {"action": "review", "prompt": "Review this"},
        context,
    )
    assert result.status == ResultStatus.FAILURE
    assert result.error.code.value == "validation_error"

@pytest.mark.asyncio
async def test_health_check(tool):
    health = await tool.health_check()
    assert health["status"] == "healthy"
    assert health["api_key_configured"] is True
```

### Integration Test Pattern

```python
@pytest.mark.integration
@pytest.mark.asyncio
async def test_full_pipeline():
    from src.tools.executor import ToolExecutor
    from src.tools.registry import ToolRegistry

    registry = ToolRegistry()
    executor = ToolExecutor(default_timeout=120.0)

    tool = MyToolAdapter(MyToolConfig(api_key=os.getenv("MY_API_KEY")))
    registry.register(tool, tags={"code_generation"})
    executor.register(tool)
    await executor.setup()

    context = ToolContext(
        caller_id="integration-test",
        permissions={"api_access", "*"},
    )

    result = await executor.run(
        "my_tool",
        {"action": "generate", "prompt": "Fibonacci sequence", "language": "python"},
        context,
    )
    assert result.status == ResultStatus.SUCCESS

    await executor.teardown()
```

## Publishing Checklist

```mermaid
flowchart LR
    subgraph "Pre-Publish"
        A["Code complete"]
        B["Tests pass"]
        C["Type hints"]
        D["Docstrings"]
        E["Schema defined"]
    end

    subgraph "Publish"
        F["Add to adapters/__init__.py"]
        G["Update __all__ exports"]
        H["Register in ToolRegistry"]
    end

    subgraph "Post-Publish"
        I["Verify health_check"]
        J["Run smoke test"]
    end

    A --> F
    B --> F
    C --> F
    D --> F
    E --> F
    F --> G
    G --> H
    H --> I
    I --> J
```

1. All tests pass (`pytest tests/`)
2. Type hints on all public methods
3. Docstrings on class and public methods
4. `get_schema()` returns valid JSON-Schema
5. `get_capabilities()` returns meaningful capabilities
6. `health_check()` verifies dependencies
7. Added to `adapters/__init__.py` exports
8. Registered with `ToolRegistry` and `ToolExecutor`
9. Smoke test passes
