# Adapter Guide

This guide covers the 15 third-party tool adapters shipped with the system. Each adapter wraps an external coding agent or IDE integration and exposes it through the `BaseTool` interface for uniform execution via the `ToolExecutor` and `ToolRegistry`.

## Adapter Comparison Matrix

| Adapter | Agent Type | Communication | Capabilities | Sandbox | LSP |
|---------|-----------|---------------|-------------|---------|-----|
| **Claude Code** | CLI agent | subprocess | generate, edit, review, test | default/permissive | no |
| **Codex** | CLI agent | subprocess | generate, edit, review, test | strict/default/permissive | no |
| **OpenCode** | CLI agent | subprocess | generate, edit, review | default | no |
| **Cursor** | IDE | IPC socket + CLI | generate, edit, review, refactor, chat | editor-managed | yes |
| **Copilot** | IDE plugin | HTTP API | suggest, edit, explain, chat | editor-managed | yes |
| **Aider** | CLI agent | subprocess | generate, edit, commit | git-managed | no |
| **Cline** | VS Code ext | subprocess + IPC | generate, edit, browser | editor-managed | yes |
| **Continue** | IDE plugin | subprocess + IPC | generate, edit, autocomplete | editor-managed | yes |
| **Windsurf** | IDE | subprocess + IPC | generate, edit, chat | editor-managed | yes |
| **Sourcegraph** | Cloud + CLI | HTTP API | search, suggest, edit | cloud-managed | yes |
| **Devin** | Cloud agent | HTTP API | generate, edit, test, deploy | cloud-managed | no |
| **SWE Agent** | CLI agent | subprocess | generate, edit, test | docker | no |
| **Auto Code Rover** | CLI agent | subprocess | generate, edit, search | docker | no |
| **OpenHands** | CLI agent | subprocess + HTTP | generate, edit, browse, shell | docker | no |
| **Agentless** | CLI agent | subprocess | generate, edit | docker | no |

## Adapter Configuration Diagram

```mermaid
graph TB
    subgraph "Adapter Configuration Pattern"
        direction TB
        Config["AdapterConfig dataclass"]
        Base["ToolConfig (from base.py)"]
        Adapter["XxxAdapter(BaseTool)"]

        Config -->|"converted to"| Base
        Base -->|"passed to"| Adapter
    end

    subgraph "Per-Adapter Config Fields"
        direction TB
        Binary["binary: str (CLI path)"]
        Timeout["timeout: float"]
        Workdir["workdir: str"]
        Env["env: Dict[str,str]"]
        Extra["agent-specific fields"]
    end

    Config --> Binary
    Config --> Timeout
    Config --> Workdir
    Config --> Env
    Config --> Extra
```

Every adapter follows the same pattern:

1. Define a `XxxConfig` dataclass with agent-specific fields.
2. Subclass `BaseTool` and call `super().__init__(config=self._make_config())`.
3. Implement `_execute()` to shell out to the agent CLI or HTTP API.
4. Implement `get_schema()` returning a JSON-Schema dict.
5. Implement `get_capabilities()` for registry discovery.
6. Optionally override `setup()` for binary detection and `health_check()`.

## Communication Patterns

```mermaid
graph LR
    subgraph "CLI Adapters"
        direction TB
        CLI["subprocess.run() / asyncio.create_subprocess_exec()"]
        CLI -->|"stdout/stderr"| Parse["JSON / text parsing"]
        CLI -->|"exit code"| Result["ToolResult"]
    end

    subgraph "HTTP Adapters"
        direction TB
        HTTP["aiohttp / httpx"]
        HTTP -->|"POST / JSON"| API["Agent API"]
        HTTP -->|"response"| Parse2["JSON parsing"]
        Parse2 --> Result2["ToolResult"]
    end

    subgraph "IDE Adapters"
        direction TB
        IPC["IPC socket / LSP"]
        IPC -->|"message"| Editor["Editor Process"]
        IPC -->|"response"| Parse3["JSON parsing"]
        Parse3 --> Result3["ToolResult"]
    end
```

### CLI Adapters (Claude Code, Codex, OpenCode, Aider, SWE Agent, Auto Code Rover, Agentless, OpenHands)

```mermaid
sequenceDiagram
    participant Adapter
    participant Process as subprocess
    participant Agent as CLI Agent

    Adapter->>Adapter: validate_input(params)
    Adapter->>Process: create_subprocess_exec(binary, args...)
    Process->>Agent: spawn process
    Agent-->>Process: stdout + stderr
    Process-->>Adapter: returncode + output
    Adapter->>Adapter: parse output
    Adapter-->>Adapter: ToolResult(success/failure)
```

### HTTP Adapters (Sourcegraph, Devin, Copilot)

```mermaid
sequenceDiagram
    participant Adapter
    participant Client as aiohttp.ClientSession
    participant API as Agent API

    Adapter->>Adapter: validate_input(params)
    Adapter->>Client: POST /endpoint (JSON body)
    Client->>API: HTTP request
    API-->>Client: JSON response
    Client-->>Adapter: response data
    Adapter->>Adapter: parse response
    Adapter-->>Adapter: ToolResult(success/failure)
```

### IDE Adapters (Cursor, Cline, Continue, Windsurf)

```mermaid
sequenceDiagram
    participant Adapter
    participant IPC as IPC Socket / stdio
    participant IDE as IDE Process

    Adapter->>Adapter: validate_input(params)
    Adapter->>IPC: send command (JSON)
    IPC->>IDE: forward to editor
    IDE-->>IPC: response (JSON)
    IPC-->>Adapter: parse response
    Adapter-->>Adapter: ToolResult(success/failure)
```

## Capability Matrix

| Capability | Claude Code | Codex | OpenCode | Cursor | Copilot | Aider | Cline | Continue | Windsurf | Sourcegraph | Devin | SWE Agent | Auto Code Rover | OpenHands | Agentless |
|------------|:-----------:|:-----:|:--------:|:------:|:-------:|:-----:|:-----:|:--------:|:--------:|:-----------:|:-----:|:---------:|:---------------:|:---------:|:---------:|
| code_generate | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| code_edit | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes | yes |
| code_review | yes | yes | yes | yes | yes | no | no | yes | yes | no | yes | no | no | no | no |
| code_refactor | no | no | no | yes | no | no | no | yes | no | yes | yes | no | no | no | no |
| code_test | yes | yes | no | no | no | no | no | no | no | no | yes | yes | yes | no | no |
| chat | no | no | no | yes | yes | no | yes | no | yes | yes | yes | no | no | yes | no |
| search_code | no | no | no | no | no | no | no | no | no | yes | no | no | yes | no | no |
| browse_web | no | no | no | no | no | no | yes | no | no | no | yes | no | no | yes | no |
| shell_exec | no | no | no | no | no | no | no | no | no | no | yes | no | no | yes | no |
| git_ops | no | no | no | no | no | yes | no | no | no | no | yes | no | no | no | no |

## Integration Patterns

### Pattern 1: Register and Execute

```python
from src.tools.adapters import CursorAdapter
from src.tools.executor import ToolExecutor
from src.tools.base import ToolContext

executor = ToolExecutor()
adapter = CursorAdapter(CursorConfig(binary="/usr/bin/cursor"))
executor.register(adapter)

result = await executor.run("cursor", {
    "action": "generate",
    "prompt": "Write a binary search function",
    "language": "python",
}, context=ToolContext(caller_id="agent-1"))
```

### Pattern 2: Capability-Based Discovery

```python
from src.tools.registry import ToolRegistry, DiscoveryQuery

registry = ToolRegistry()
# ... register adapters ...

# Find all tools that can generate code
generators = registry.discover(DiscoveryQuery(capability="code_generate"))
for tool in generators:
    name = tool.get_config().name
    print(f"Available generator: {name}")
```

### Pattern 3: Parallel Execution Across Adapters

```python
results = await executor.run_many([
    ("cursor", {"action": "generate", "prompt": "Write function A"}),
    ("claude_code", {"action": "generate", "prompt": "Write function B"}),
    ("copilot", {"action": "suggest", "context": "file.py"}),
])
# All three run concurrently, gated by the semaphore
```

### Pattern 4: Adapter Fallback Chain

```python
from src.tools.composer import ToolComposer

composer = ToolComposer(executor)
composer.chain("cursor", "claude_code", "codex")  # tries in order
result = await composer.execute(params, context)
# If cursor fails, tries claude_code, then codex
```

## Adapter Health Check

Each adapter implements `health_check()` to verify the underlying agent is available:

```mermaid
graph TB
    Health["health_check()"]
    Detect["Detect binary / API"]
    Version["Get version info"]
    Ping["Ping / connectivity test"]

    Health --> Detect
    Detect -->|"found"| Version
    Detect -->|"not found"| Unhealthy["status: unhealthy"]
    Version --> Ping
    Ping -->|"reachable"| Healthy["status: healthy"]
    Ping -->|"unreachable"| Unhealthy
```

Typical health check returns:

```json
{
  "tool": "cursor",
  "status": "healthy",
  "binary_path": "/usr/bin/cursor",
  "version": "0.45.0",
  "enabled": true,
  "execution_count": 142,
  "avg_duration_ms": 1250.3
}
```

## Adding a New Adapter

1. Create `src/tools/adapters/my_agent.py`.
2. Define a `MyAgentConfig` dataclass.
3. Subclass `BaseTool`, implement `_execute()`, `get_schema()`, `get_capabilities()`.
4. Add to `adapters/__init__.py` exports.
5. Register with `ToolRegistry` or `ToolExecutor`.

See [CREATING_TOOLS.md](CREATING_TOOLS.md) for the full process.
