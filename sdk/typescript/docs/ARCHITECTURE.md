# SDK Architecture

## Overview

The Multi-Agent Engineering System TypeScript SDK is structured as a modular, typed client library covering all 20 API modules. The architecture follows a layered design with clear separation of concerns.

## Layer Diagram

```mermaid
graph TB
    subgraph "Application Layer"
        A[User Code] --> B[MultiAgentClient]
    end

    subgraph "Namespace Layer"
        B --> C[PromptsNamespace]
        B --> D[AgentsNamespace]
        B --> E[GraphsNamespace]
        B --> F[EvalsNamespace]
        B --> G[MemoryNamespace]
        B --> H[TasksNamespace]
        B --> I[KnowledgeNamespace]
        B --> J[RulesNamespace]
        B --> K[SkillsNamespace]
        B --> L[ModelsNamespace]
        B --> M[ToolsNamespace]
        B --> N[LoopsNamespace]
        B --> O[ContextNamespace]
        B --> P[HooksNamespace]
        B --> Q[SelfEvolutionNamespace]
        B --> R[StorageNamespace]
        B --> S[TokenOptimizationNamespace]
        B --> T[ServerNamespace]
    end

    subgraph "Infrastructure Layer"
        C --> U[HTTP Client / Axios]
        D --> U
        E --> U
        F --> U
        G --> U
        H --> U
        I --> U
        J --> U
        K --> U
        L --> U
        M --> U
        N --> U
        O --> U
        P --> U
        Q --> U
        R --> U
        S --> U
        T --> U
        U --> V[Auth Provider]
        U --> W[Retry Logic]
        U --> X[Error Handling]
    end

    subgraph "Support Modules"
        Y[Config] -.-> B
        Z[BatchRunner] -.-> B
        AA[StreamManager] -.-> B
        AB[WebhookManager] -.-> B
        AC[Paginator] -.-> B
    end
```

## Class Diagram

```mermaid
classDiagram
    class MultiAgentClient {
        -config: SDKConfig
        -axiosInstance: AxiosInstance
        +prompts: PromptsNamespace
        +agents: AgentsNamespace
        +graphs: GraphsNamespace
        +evals: EvalsNamespace
        +memory: MemoryNamespace
        +tasks: TasksNamespace
        +knowledge: KnowledgeNamespace
        +rules: RulesNamespace
        +skills: SkillsNamespace
        +models: ModelsNamespace
        +tools: ToolsNamespace
        +loops: LoopsNamespace
        +context: ContextNamespace
        +hooks: HooksNamespace
        +selfEvolution: SelfEvolutionNamespace
        +storage: StorageNamespace
        +tokenOptimization: TokenOptimizationNamespace
        +server: ServerNamespace
        +request~T~(method, path, config) Promise~T~
        +destroy() Promise~void~
    }

    class PromptsNamespace {
        +list(params) Promise~PaginatedResponse~
        +get(id) Promise~Prompt~
        +create(payload) Promise~Prompt~
        +update(id, payload) Promise~Prompt~
        +delete(id) Promise~void~
        +versions(id) Promise~Record[]~
        +render(id, vars) Promise~string~
        +clone(id, name) Promise~Prompt~
    }

    class AgentsNamespace {
        +list(params) Promise~PaginatedResponse~
        +get(id) Promise~AgentConfig~
        +create(payload) Promise~AgentConfig~
        +update(id, payload) Promise~AgentConfig~
        +delete(id) Promise~void~
        +execute(request) Promise~ExecuteResponse~
        +executeStream(request) AsyncGenerator
        +stop(executionId) Promise~void~
        +getExecution(id) Promise~ExecuteResponse~
    }

    class MemoryNamespace {
        +list(params) Promise~PaginatedResponse~
        +get(id) Promise~MemoryEntry~
        +create(payload) Promise~MemoryEntry~
        +update(id, payload) Promise~MemoryEntry~
        +delete(id) Promise~void~
        +search(params) Promise~MemorySearchResult~
        +clear(scope, scopeId) Promise~void~
        +export(scope) Promise~MemoryEntry[]~
        +import(entries) Promise~object~
    }

    class BatchRunner {
        -client: MultiAgentClient
        -options: BatchRunnerOptions
        +run(operations) Promise~BatchResults~
        +runSuccessful(operations) Promise~unknown[]~
        +summarize(operations) Record
    }

    class StreamManager {
        -url: string
        -options: StreamManagerOptions
        +abort() void
        +getStats() StreamStats
    }

    class Paginator {
        -fetcher: PageFetcher
        -pageSize: number
        +all() Promise~T[]~
        +stats() Promise~PaginatorStats~
    }

    class WebhookManager {
        -client: MultiAgentClient
        +list(params) Promise~Webhook[]~
        +create(payload) Promise~Webhook~
        +verifySignature(payload, sig, secret) Promise~boolean~
    }

    MultiAgentClient *-- PromptsNamespace
    MultiAgentClient *-- AgentsNamespace
    MultiAgentClient *-- MemoryNamespace
    MultiAgentClient *-- BatchRunner
    MultiAgentClient *-- WebhookManager
```

## Data Flow

```mermaid
sequenceDiagram
    participant App as Application
    participant Client as MultiAgentClient
    participant NS as Namespace
    participant HTTP as Axios HTTP
    participant Auth as AuthProvider
    participant API as Multi-Agent API

    App->>Client: client.agents.execute(request)
    Client->>NS: AgentsNamespace.execute()
    NS->>HTTP: POST /api/agents/execute
    HTTP->>Auth: getHeaders()
    Auth-->>HTTP: Authorization header
    HTTP->>API: HTTP Request
    API-->>HTTP: Response (200 / error)
    
    alt Success
        HTTP-->>NS: AxiosResponse
        NS-->>App: ExecuteResponse
    else Rate Limit (429)
        HTTP-->>NS: RateLimitError
        NS->>HTTP: Retry after delay
        HTTP->>API: HTTP Request (retry)
        API-->>HTTP: Response
        HTTP-->>NS: ExecuteResponse
        NS-->>App: ExecuteResponse
    else Error
        HTTP-->>NS: MultiAgentError
        NS-->>App: throws Error
    end
```

## Error Hierarchy

```mermaid
classDiagram
    class MultiAgentError {
        +code: ErrorCode
        +statusCode: number
        +retryable: boolean
        +timestamp: string
        +toJSON() Record
    }
    class AuthenticationError
    class AuthorizationError
    class RateLimitError {
        +retryAfter: number
        +limit: number
    }
    class ValidationError {
        +fields: Array
    }
    class NotFoundError {
        +resourceType: string
        +resourceId: string
    }
    class ConflictError
    class TimeoutError {
        +timeoutMs: number
    }
    class CircuitBreakerError {
        +state: string
        +failureCount: number
    }
    class NetworkError
    class ModelError
    class AgentError
    class ToolError
    class GraphError
    class EvalError
    class MemoryError
    class StorageError
    class HookError
    class SkillError
    class LoopError
    class ContextError
    class WebhookError
    class BatchError
    class InternalError

    MultiAgentError <|-- AuthenticationError
    MultiAgentError <|-- AuthorizationError
    MultiAgentError <|-- RateLimitError
    MultiAgentError <|-- ValidationError
    MultiAgentError <|-- NotFoundError
    MultiAgentError <|-- ConflictError
    MultiAgentError <|-- TimeoutError
    MultiAgentError <|-- CircuitBreakerError
    MultiAgentError <|-- NetworkError
    MultiAgentError <|-- ModelError
    MultiAgentError <|-- AgentError
    MultiAgentError <|-- ToolError
    MultiAgentError <|-- GraphError
    MultiAgentError <|-- EvalError
    MultiAgentError <|-- MemoryError
    MultiAgentError <|-- StorageError
    MultiAgentError <|-- HookError
    MultiAgentError <|-- SkillError
    MultiAgentError <|-- LoopError
    MultiAgentError <|-- ContextError
    MultiAgentError <|-- WebhookError
    MultiAgentError <|-- BatchError
    MultiAgentError <|-- InternalError
```

## Authentication Flow

```mermaid
flowchart TD
    A[Init SDK] --> B{Auth Type?}
    B -->|api-key| C[APIKeyAuth]
    B -->|jwt| D[JWTAuth]
    B -->|none| E[NoAuth]
    
    C --> F[Bearer Token Header]
    D --> G{Token Expired?}
    G -->|No| F
    G -->|Yes| H{Refresh Token?}
    H -->|Yes| I[POST /token]
    I --> J{Success?}
    J -->|Yes| K[Update Tokens]
    J -->|No| L[Throw AuthenticationError]
    K --> F
    H -->|No| L
    
    F --> M[Attach to Request]
    E --> M
```

## File Structure

```
src/
├── index.ts           # Public API surface & re-exports
├── client.ts          # MultiAgentClient + 18 namespaces
├── types.ts           # Zod schemas & TypeScript types (20 modules)
├── errors.ts          # Error hierarchy (22 error classes)
├── auth.ts            # APIKeyAuth, JWTAuth, NoAuth
├── config.ts          # SDKConfig with Zod validation
├── pagination.ts      # Paginator, CursorPaginator
├── streaming.ts       # StreamManager, NDJSON parser
├── webhooks.ts        # WebhookManager, HMAC verification
├── batch.ts           # BatchRunner with concurrency control
└── utils.ts           # Pure utility functions
```
