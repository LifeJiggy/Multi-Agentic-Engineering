# Storage Architecture

## Overview

The storage module provides a pluggable, multi-backend persistence layer for the prompt engineering system. It abstracts away backend-specific details behind a unified `BaseStorage` interface, enabling transparent switching between SQLite, PostgreSQL, Redis, vector stores, and file-based storage.

## System Architecture

```mermaid
classDiagram
    class BaseStorage {
        <<abstract>>
        +StorageConfig config
        +StorageStats stats
        +connect()
        +disconnect()
        +health_check()
        +get(key) StorageRecord
        +put(key, value) StorageRecord
        +delete(key) bool
        +exists(key) bool
        +list_keys(prefix, limit) QueryResult
        +query(filters) QueryResult
        +get_many(keys) List~StorageRecord~
        +put_many(items) BatchResult
        +delete_many(keys) BatchResult
        +transaction() StorageTransaction
    }

    class SQLiteStorage {
        -str _db_path
        -bool _enable_wal
        -Connection _conn
        +connect()
        +get_versions(key) List~StorageRecord~
        +vacuum()
    }

    class PostgresStorage {
        -Pool _pool
        -str _schema
        +connect()
        +search_fulltext(query) QueryResult
        +backup() str
    }

    class RedisStorage {
        -str _key_prefix
        -Redis _redis
        +connect()
        +publish(channel, data)
        +subscribe(channel)
        +acquire_lock(key) bool
        +release_lock(key)
    }

    class VectorStorage {
        -VectorBackend _backend
        -Collection _collection
        +connect()
        +search_similar(embedding, top_k) List~VectorRecord~
        +upsert_vectors(records)
        +delete_vectors(ids)
    }

    class FileStorage {
        -Path _base_path
        -str _file_format
        +connect()
        +watch_directory(callback)
    }

    class CacheStorage {
        -EvictionPolicy _policy
        -int _max_size
        +connect()
        +warm_cache(keys)
        +invalidate_pattern(pattern)
        +get_stats() CacheStats
    }

    class CompositeStorage {
        -List~BaseStorage~ _backends
        -RoutingStrategy _strategy
        +connect()
        +set_primary(backend)
        +failover()
    }

    class EncryptedStorage {
        -BaseStorage _inner
        -KeyManager _key_manager
        +connect()
        +rotate_keys()
    }

    class StorageMonitor {
        -List~BaseStorage~ _targets
        -AlertConfig _alerts
        +start_monitoring()
        +check_health() Dict
        +get_metrics() Metrics
    }

    BaseStorage <|-- SQLiteStorage
    BaseStorage <|-- PostgresStorage
    BaseStorage <|-- RedisStorage
    BaseStorage <|-- VectorStorage
    BaseStorage <|-- FileStorage
    BaseStorage <|-- CacheStorage
    BaseStorage <|-- CompositeStorage
    BaseStorage <|-- EncryptedStorage
```

## Data Flow: Read Path

```mermaid
flowchart TD
    A[Client Request] --> B{CompositeStorage?}
    B -->|Yes| C[Check Cache Layer]
    B -->|No| D[Route to Backend]
    C --> E{Cache Hit?}
    E -->|Yes| F[Return Cached Record]
    E -->|No| G[Read from Primary Backend]
    G --> H{Record Found?}
    H -->|Yes| I[Populate Cache]
    H -->|No| J[Return None]
    I --> F
    D --> K[Backend-Specific Query]
    K --> L{EncryptedStorage?}
    L -->|Yes| M[Decrypt Value]
    L -->|No| N[Return Raw Record]
    M --> N
    N --> O[Apply TTL Check]
    O --> P{Expired?}
    P -->|Yes| Q[Delete & Return None]
    P -->|No| R[Return Record]
    F --> S[Update Access Stats]
    R --> S
    S --> T[Notify Observers]
```

## Data Flow: Write Path

```mermaid
flowchart TD
    A[Client Write Request] --> B{EncryptedStorage?}
    B -->|Yes| C[Encrypt Value]
    B -->|No| D[Pass Through]
    C --> E[Route to Backend]
    D --> E
    E --> F{Write-Through Cache?}
    F -->|Yes| G[Write to Cache + Primary]
    F -->|No| H{Write-Behind Mode?}
    H -->|Yes| I[Write to Cache, Queue Async Write]
    H -->|No| J[Write to Backend Only]
    G --> K[Generate StorageRecord]
    I --> K
    J --> K
    K --> L[Update Version]
    L --> M[Calculate Checksum]
    M --> N[Notify Observers]
    N --> O[Update Stats]
    O --> P[Return StorageRecord]
    I --> Q[Background Flush]
    Q --> R[Write to Primary]
    R --> S{Write Successful?}
    S -->|Yes| T[Remove from Queue]
    S -->|No| U[Retry with Backoff]
    U --> R
```

## Backend Selection Decision Tree

```mermaid
flowchart TD
    A[Choose Backend] --> B{Primary Use Case?}
    B -->|Cache / Session| C{Need Persistence?}
    B -->|Primary Data Store| D{Deployment Scale?}
    B -->|Semantic Search| E[Vector Storage]
    B -->|Local / Dev| F[File Storage]
    B -->|Prototype / Test| G[SQLite]

    C -->|Yes| H[Redis + AOF Persistence]
    C -->|No| I[Redis + RDB Only]

    D -->|Single Node| G
    D -->|Multi Node / HA| J[PostgreSQL]

    J --> K{Need Real-Time?}
    K -->|Yes| L[PostgreSQL + Redis Cache]
    K -->|No| M[PostgreSQL Only]

    E --> N{Scale?}
    N -->|Small / Dev| O[Chroma / In-Memory]
    N -->|Production| P[Qdrant / Pinecone]

    G --> Q{Need Versioning?}
    Q -->|Yes| R[SQLite + Version Table]
    Q -->|No| S[SQLite Simple]

    F --> T{Atomic Writes?}
    T -->|Yes| U[File + Temp Rename]
    T -->|No| V[File Direct Write]

    style A fill:#4a9eff,color:#fff
    style E fill:#9b59b6,color:#fff
    style L fill:#27ae60,color:#fff
    style P fill:#e74c3c,color:#fff
```

## Consistency Model

The system supports three consistency modes configured per backend or composite setup:

| Mode | Description | Use Case |
|------|-------------|----------|
| **Strong** | Every read sees the latest write. Backends use transactions. | Financial data, configuration |
| **Eventual** | Writes propagate asynchronously. Reads may see stale data temporarily. | Analytics, logging, caching |
| **Causal** | Within a session, reads are ordered with respect to prior writes. | User sessions, collaborative editing |

## Transaction Support

The `StorageTransaction` class provides ACID-like guarantees for multi-operation sequences:

1. **Buffer Phase** — Operations are recorded but not executed.
2. **Commit Phase** — Operations execute sequentially. On failure, the transaction rolls back.
3. **Rollback Phase** — If any operation fails, successful operations are undone via compensating actions.

```mermaid
sequenceDiagram
    participant Client
    participant Transaction
    participant Storage

    Client->>Transaction: put("a", 1)
    Note right of Transaction: Buffered
    Client->>Transaction: put("b", 2)
    Note right of Transaction: Buffered
    Client->>Transaction: delete("c")
    Note right of Transaction: Buffered
    Client->>Transaction: commit()
    Transaction->>Storage: put("a", 1)
    Storage-->>Transaction: OK
    Transaction->>Storage: put("b", 2)
    Storage-->>Transaction: OK
    Transaction->>Storage: delete("c")
    Storage-->>Transaction: OK
    Transaction-->>Client: BatchResult(success=3)
```

## Key Design Decisions

1. **Async-First** — All backend operations are `async/await` for non-blocking I/O.
2. **Observer Pattern** — StorageObserver protocol enables cross-cutting concerns (logging, metrics, invalidation) without coupling.
3. **Versioned Records** — Every write increments a version counter, enabling optimistic concurrency control.
4. **TTL-Based Expiry** — Records can have automatic expiration, enforced on read or via periodic cleanup.
5. **Pluggable Backends** — Adding a new backend requires implementing `BaseStorage` ABC (7 abstract methods).
