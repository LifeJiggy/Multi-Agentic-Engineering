# Server Architecture

## Overview

The server module provides a FastAPI-based HTTP/WS backend for the Prompt Engineering System. It exposes REST and WebSocket endpoints, applies middleware for auth/rate-limiting/logging, validates incoming payloads through Pydantic schemas, and delegates business logic to service-layer components.

## Component Diagram

```mermaid
classDiagram
    class FastAPIApp {
        +include_router()
        +add_middleware()
        +exception_handler()
        +state
    }

    class Router {
        +prefix: str
        +tags: list[str]
        +get(path)
        +post(path)
        +put(path)
        +delete(path)
        +websocket(path)
    }

    class Middleware {
        +__call__(scope, receive, send)
    }

    class AuthMiddleware {
        +__call__(scope, receive, send)
        +validate_token()
        +extract_user()
    }

    class RateLimitMiddleware {
        +__call__(scope, receive, send)
        +check_rate_limit()
        +increment_counter()
    }

    class LoggingMiddleware {
        +__call__(scope, receive, send)
        +log_request()
        +log_response()
    }

    class SchemaBase {
        +model_validate()
        +model_dump()
    }

    class RequestSchema {
        +prompt: str
        +context: dict
        +metadata: dict
    }

    class ResponseSchema {
        +status: str
        +data: Any
        +errors: list[str]
    }

    class ExceptionHandler {
        +__call__(exc)
        +format_error()
    }

    class PromptService {
        +process_prompt()
        +stream_response()
        +get_history()
    }

    class GraphService {
        +create_graph()
        +execute_graph()
        +get_graph_status()
    }

    class AgentService {
        +create_agent()
        +execute_agent()
        +list_agents()
    }

    class ConnectionManager {
        +connect()
        +disconnect()
        +broadcast()
        +send_personal()
    }

    FastAPIApp --> Router
    FastAPIApp --> Middleware
    FastAPIApp --> ExceptionHandler
    Router --> SchemaBase
    AuthMiddleware --> Middleware
    RateLimitMiddleware --> Middleware
    LoggingMiddleware --> Middleware
    RequestSchema --> SchemaBase
    ResponseSchema --> SchemaBase
    PromptService --> ConnectionManager
    GraphService --> ConnectionManager
    AgentService --> ConnectionManager
```

## Request Flow

```mermaid
flowchart TD
    Client -->|HTTP/WS Request| Server
    Server --> LoggingMiddleware
    LoggingMiddleware -->|Log entry| AuthMiddleware
    AuthMiddleware -->|Token validation| RateLimitMiddleware
    RateLimitMiddleware -->|Rate check| Router
    Router --> SchemaValidation
    SchemaValidation -->|Valid| BusinessLogic
    SchemaValidation -->|Invalid| ErrorFormatter
    BusinessLogic -->|Delegates to| ServiceLayer
    ServiceLayer -->|Response| ResponseFormatter
    ResponseFormatter --> LoggingMiddleware
    LoggingMiddleware -->|Log exit| Client
    ErrorFormatter --> LoggingMiddleware
```

## Middleware Stack

| Order | Middleware | Purpose |
|-------|-----------|---------|
| 1 | `LoggingMiddleware` | Logs request/response with timing |
| 2 | `AuthMiddleware` | JWT validation, user extraction |
| 3 | `RateLimitMiddleware` | Per-user request throttling |
| 4 | `CORSMiddleware` | Cross-origin request handling |

## Directory Structure

```
server/
├── __init__.py          # Package init, app factory
├── app.py               # FastAPI application setup
├── ARCHITECTURE.md      # This file
├── API_GUIDE.md         # API usage guide
├── ENDPOINTS.md         # Endpoint reference
├── DEPLOYMENT.md        # Deployment guide
├── websocket_handler.py # WebSocket connection management
├── background_tasks.py  # Async background tasks
├── api_validator.py     # Request validation
├── server_monitor.py    # Metrics and monitoring
├── middleware/           # Auth, rate-limit, logging
│   ├── __init__.py
│   ├── auth.py
│   ├── rate_limit.py
│   └── logging.py
├── routes/              # API route handlers
│   ├── __init__.py
│   ├── prompt.py
│   ├── graph.py
│   ├── agent.py
│   └── health.py
└── schemas/             # Pydantic models
    ├── __init__.py
    ├── request.py
    └── response.py
```

## Data Flow Diagram

```mermaid
flowchart LR
    subgraph Client
        Browser
        CLI
        MobileApp
    end

    subgraph Server
        API[FastAPI Router]
        Auth[Auth Layer]
        WS[WebSocket Handler]
        Tasks[Background Tasks]
        Monitor[Server Monitor]
    end

    subgraph Services
        Prompt[PromptService]
        Graph[GraphService]
        Agent[AgentService]
    end

    subgraph Storage
        DB[(Database)]
        Cache[(Redis Cache)]
        Queue[Task Queue]
    end

    Browser -->|REST| API
    CLI -->|REST| API
    MobileApp -->|WebSocket| WS
    API --> Auth
    Auth --> Prompt
    Auth --> Graph
    Auth --> Agent
    WS --> Tasks
    Prompt --> DB
    Graph --> DB
    Agent --> Cache
    Tasks --> Queue
    Monitor -->|Metrics| Cache
```

## State Management

The application maintains state through `app.state`:

```python
app.state.config          # Application configuration
app.state.auth_handler    # JWT authentication handler
app.state.rate_limiter    # Rate limiter instance
app.state.prompt_service  # Prompt processing service
app.state.graph_service   # Graph execution service
app.state.agent_service   # Agent orchestration service
app.state.ws_manager      # WebSocket connection manager
app.state.task_manager    # Background task manager
app.state.monitor         # Server monitoring instance
app.state.validator       # API request validator
```

## Error Handling Strategy

All errors are caught by exception handlers and formatted into a consistent response:

```mermaid
flowchart TD
    Exception[Exception Thrown]
    Exception --> HTTPException{FastAPI HTTPException}
    Exception --> ValidationError{Pydantic ValidationError}
    Exception --> ServiceError{Service Layer Error}
    Exception --> UnknownError{Unhandled Exception}

    HTTPException --> HTTPResponse[Standard HTTP Error]
    ValidationError --> 422[422 Unprocessable Entity]
    ServiceError --> 500[500 Internal Server Error]
    UnknownError --> 500

    422 --> FormattedError[Formatted Error Response]
    500 --> FormattedError
    HTTPResponse --> FormattedError

    FormattedError --> Client
```

## Performance Considerations

- **Async I/O**: All route handlers are `async def` to leverage uvloop
- **Connection pooling**: Database connections are pooled via SQLAlchemy async
- **Middleware ordering**: Logging wraps everything for accurate timing; auth runs before rate limiting
- **WebSocket**: Separate connection manager with heartbeat for long-lived connections
- **Background tasks**: Non-blocking execution via asyncio with result caching in Redis
