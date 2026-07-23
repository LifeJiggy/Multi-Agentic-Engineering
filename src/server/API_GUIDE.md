# API Guide

## Base URL

```
https://api.prompt-system.com/v1
```

## Request Lifecycle

```mermaid
sequenceDiagram
    participant Client
    participant Gateway
    participant Auth
    participant RateLimiter
    participant Router
    participant Validator
    participant Service
    participant Storage
    participant WebSocket

    Client->>Gateway: HTTP Request / WebSocket Message
    Gateway->>Auth: Validate JWT token
    Auth->>RateLimiter: Check rate limits
    RateLimiter->>Router: Route to endpoint
    Router->>Validator: Validate request schema
    Validator->>Service: Process request
    Service->>Storage: Query / Update data
    Storage-->>Service: Result
    Service-->>WebSocket: Stream updates (if WS)
    Service-->>Validator: Raw response
    Validator-->>Router: Validated response
    Router-->>Client: HTTP Response / WS Message
```

## Authentication

### Obtaining a Token

```mermaid
flowchart TD
    Client[Client] -->|POST /auth/token| AuthServer[Auth Server]
    AuthServer -->|Validate credentials| UserDB[(User DB)]
    AuthServer -->|Generate JWT| Client
    Client -->|JWT in header| API[API]
    API -->|Validate JWT| JWTValidator[JWT Validator]
    JWTValidator -->|Valid| Route[Route Handler]
    JWTValidator -->|Expired| RefreshFlow[Refresh Flow]
    JWTValidator -->|Invalid| 401[401 Unauthorized]
    RefreshFlow -->|POST /auth/refresh| AuthServer
```

### Token Usage

```bash
# Include token in Authorization header
curl -H "Authorization: Bearer <token>" \
     https://api.prompt-system.com/v1/prompts
```

### Token Refresh

Tokens expire after 3600 seconds. Use the refresh endpoint:

```bash
curl -X POST https://api.prompt-system.com/v1/auth/refresh \
     -H "Content-Type: application/json" \
     -d '{"refresh_token": "<refresh_token>"}'
```

## Rate Limiting

```mermaid
flowchart TD
    Request[Incoming Request] --> CheckBucket{Token Bucket}
    CheckBucket -->|Has tokens| Allow[Allow Request]
    CheckBucket -->|Empty bucket| Reject[429 Too Many Requests]
    Allow --> Decrement[Decrement tokens]
    Decrement --> Process[Process request]
    Process --> Refill[Refill bucket on timer]
    Refill --> CheckBucket

    subgraph "Rate Limit Headers"
        XRateLimit[X-RateLimit-Limit]
        XRemaining[X-RateLimit-Remaining]
        XReset[X-RateLimit-Reset]
    end
```

### Default Limits

| Tier | Requests/min | Requests/hour |
|------|-------------|---------------|
| Free | 30 | 500 |
| Pro | 120 | 5000 |
| Enterprise | 600 | 30000 |

### Headers Returned

```
X-RateLimit-Limit: 120
X-RateLimit-Remaining: 97
X-RateLimit-Reset: 1640000000
Retry-After: 15          # Only on 429
```

## Error Handling

```mermaid
flowchart TD
    Error[Error Occurs] --> Classify{Error Type}
    Classify -->|4xx| ClientError[Client Error]
    Classify -->|5xx| ServerError[Server Error]

    ClientError --> NotFound[404 Not Found]
    ClientError --> Validation[422 Validation Error]
    ClientError --> AuthErr[401 Unauthorized]
    ClientError --> RateErr[429 Rate Limited]

    ServerError --> Internal[500 Internal Server Error]
    ServerError --> Timeout[504 Gateway Timeout]

    NotFound --> Format[Error Response]
    Validation --> Format
    AuthErr --> Format
    RateErr --> Format
    Internal --> Format
    Timeout --> Format

    Format --> Client
```

### Error Response Format

```json
{
  "status": "error",
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request body is invalid",
    "details": [
      {
        "field": "prompt",
        "message": "String must have at least 1 character"
      }
    ],
    "request_id": "req_abc123",
    "timestamp": "2026-07-21T10:00:00Z"
  }
}
```

### Common Error Codes

| Code | Status | Description |
|------|--------|-------------|
| `INVALID_TOKEN` | 401 | JWT token is invalid or expired |
| `INSUFFICIENT_PERMISSIONS` | 403 | User lacks required permissions |
| `NOT_FOUND` | 404 | Resource does not exist |
| `VALIDATION_ERROR` | 422 | Request body fails schema validation |
| `RATE_LIMITED` | 429 | Too many requests |
| `INTERNAL_ERROR` | 500 | Unexpected server error |
| `SERVICE_UNAVAILABLE` | 503 | Backend service unavailable |

## Pagination

### Cursor-Based Pagination

```mermaid
flowchart LR
    First[GET /prompts?limit=20] -->|response| FirstPage
    FirstPage -->|next_cursor| Second[GET /prompts?limit=20&cursor=eyJpZCI6MjB9]
    Second -->|response| SecondPage
    SecondPage -->|next_cursor| Third[GET /prompts?limit=20&cursor=eyJpZCI6NDB9]
    Third -->|response| ThirdPage
    ThirdPage -->|next_cursor: null| End[No more results]
```

### Response with Pagination

```json
{
  "status": "success",
  "data": [...],
  "pagination": {
    "limit": 20,
    "next_cursor": "eyJpZCI6MjB9",
    "has_more": true,
    "total": 145
  }
}
```

## WebSocket Protocol

### Connection

```mermaid
sequenceDiagram
    participant Client
    participant Server

    Client->>Server: WS Connect /ws?token=JWT
    Server->>Server: Validate token
    Server-->>Client: {"type": "connected", "session_id": "..."}

    loop Heartbeat
        Client-->>Server: {"type": "ping"}
        Server-->>Client: {"type": "pong"}
    end

    Client->>Server: {"type": "subscribe", "channel": "graph_exec"}
    Server-->>Client: {"type": "subscribed", "channel": "graph_exec"}

    Client->>Server: {"type": "message", "data": {...}}
    Server-->>Client: {"type": "message", "data": {...}}

    Client->>Server: WS Disconnect
    Server->>Server: Cleanup connection
```

### Message Types

| Type | Direction | Purpose |
|------|-----------|---------|
| `connected` | Server→Client | Connection established |
| `ping` | Client→Server | Heartbeat |
| `pong` | Server→Client | Heartbeat response |
| `subscribe` | Client→Server | Subscribe to channel |
| `subscribed` | Server→Client | Subscription confirmed |
| `message` | Bidirectional | Data message |
| `error` | Server→Client | Error notification |
| `stream_update` | Server→Client | Real-time streaming data |

## API Versioning

All endpoints are versioned via URL prefix (`/v1/`). Breaking changes are introduced in new version prefixes. The current version is `v1`.

## Request/Response Conventions

- **Content-Type**: Always `application/json` (except file uploads)
- **Date format**: ISO 8601 (`2026-07-21T10:00:00Z`)
- **IDs**: String format (`prompt_abc123`, `graph_xyz789`)
- **Boolean fields**: Use `true`/`false`, never `1`/`0`
- **Null fields**: Omitted from response, not sent as `null`
