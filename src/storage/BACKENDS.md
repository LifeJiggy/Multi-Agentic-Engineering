# Backend Comparison

## Comparison Matrix

```mermaid
quadrantChart
    title Backend Selection Matrix
    x-axis "Low Throughput" --> "High Throughput"
    y-axis "Simple" --> "Complex"
    quadrant-1 "High-Performance"
    quadrant-2 "Optimal"
    quadrant-3 "Basic"
    quadrant-4 "Specialized"
    "SQLite": [0.25, 0.3]
    "PostgreSQL": [0.7, 0.7]
    "Redis": [0.9, 0.4]
    "Vector Store": [0.5, 0.8]
    "File Storage": [0.15, 0.2]
    "Cache Storage": [0.85, 0.5]
    "Composite": [0.8, 0.85]
```

## Performance Characteristics

| Backend | Read Latency | Write Latency | Max Throughput | Memory | Disk | Concurrency |
|---------|-------------|---------------|----------------|--------|------|-------------|
| **SQLite** | 0.1–1 ms | 1–5 ms | ~10K ops/s | Low | Single file | WAL-mode concurrent reads, serialized writes |
| **PostgreSQL** | 0.5–2 ms | 2–10 ms | ~100K ops/s | Medium | Multi-file | Full concurrent access with connection pool |
| **Redis** | 0.01–0.1 ms | 0.05–0.2 ms | ~500K ops/s | High (in-memory) | Optional AOF/RDB | Single-threaded command pipeline |
| **Vector Store** | 5–50 ms | 10–100 ms | ~5K queries/s | High | Depends on backend | Index-level locking |
| **File Storage** | 1–10 ms | 2–20 ms | ~2K ops/s | Low | Directory tree | OS-level file locking |
| **Cache (LRU)** | 0.001–0.05 ms | 0.001–0.05 ms | ~1M ops/s | Configurable | None | Thread-safe dict |

## Per-Backend Data Flow Diagrams

### SQLite Data Flow

```mermaid
flowchart LR
    A[Application] --> B[SQLiteStorage]
    B --> C[asyncio.Lock]
    C --> D[sqlite3 Connection]
    D --> E[WAL Journal]
    D --> F[records Table]
    D --> G[record_versions Table]
    E --> H[.db File on Disk]
    F --> H
    G --> H

    style B fill:#3498db,color:#fff
    style E fill:#e67e22,color:#fff
    style H fill:#95a5a6,color:#fff
```

### PostgreSQL Data Flow

```mermaid
flowchart LR
    A[Application] --> B[PostgresStorage]
    B --> C[Connection Pool]
    C --> D[Pool Connection 1]
    C --> E[Pool Connection 2]
    C --> F[Pool Connection N]
    D --> G[PostgreSQL Server]
    E --> G
    F --> G
    G --> H[records Table]
    G --> I[record_versions Table]
    H --> J[JSONB Index]
    I --> J

    style B fill:#2ecc71,color:#fff
    style G fill:#2980b9,color:#fff
    style J fill:#8e44ad,color:#fff
```

### Redis Data Flow

```mermaid
flowchart LR
    A[Application] --> B[RedisStorage]
    B --> C[Key Prefix Layer]
    C --> D[Serializer]
    D --> E[aioredis Client]
    E --> F[Redis Server]
    F --> G[Memory Store]
    F --> H[AOF File]
    F --> I[RDB Snapshot]

    style B fill:#e74c3c,color:#fff
    style G fill:#f39c12,color:#fff
    style F fill:#c0392b,color:#fff
```

### Vector Storage Data Flow

```mermaid
flowchart LR
    A[Application] --> B[VectorStorage]
    B --> C{Backend}
    C --> D[Chroma]
    C --> E[Qdrant]
    C --> F[Pinecone]
    D --> G[In-Memory Index]
    E --> H[On-Disk Index]
    F --> I[Cloud Service]
    G --> J[Embeddings + Metadata]
    H --> J
    I --> J

    style B fill:#9b59b6,color:#fff
    style G fill:#1abc9c,color:#fff
    style I fill:#3498db,color:#fff
```

### File Storage Data Flow

```mermaid
flowchart LR
    A[Application] --> B[FileStorage]
    B --> C[Path Builder]
    C --> D[Directory Structure]
    D --> E[JSON Files]
    D --> F[Binary Files]
    E --> G[Atomic Write via Temp + Rename]
    F --> G

    style B fill:#f39c12,color:#fff
    style G fill:#27ae60,color:#fff
```

## Migration Paths Between Backends

```mermaid
flowchart TD
    subgraph "Source Backends"
        A1[SQLite]
        A2[PostgreSQL]
        A3[Redis]
        A4[File Storage]
        A5[Vector Store]
    end

    subgraph "Migration Manager"
        B[MigrationManager]
        C[Schema Mapping]
        D[Batch Transfer]
        E[Integrity Check]
        F[Rollback Log]
    end

    subgraph "Target Backends"
        G1[SQLite]
        G2[PostgreSQL]
        G3[Redis]
        G4[File Storage]
        G5[Vector Store]
        G6[Composite]
    end

    A1 --> B
    A2 --> B
    A3 --> B
    A4 --> B
    A5 --> B
    B --> C
    C --> D
    D --> E
    E --> F
    D --> G1
    D --> G2
    D --> G3
    D --> G4
    D --> G5
    D --> G6

    style B fill:#e74c3c,color:#fff
    style E fill:#27ae60,color:#fff
    style F fill:#e67e22,color:#fff
```

### Migration Compatibility Matrix

| Source → Target | SQLite | PostgreSQL | Redis | File | Vector |
|-----------------|--------|------------|-------|------|--------|
| **SQLite** | — | Full (schema transform) | Key-value only | Full | Embeddings required |
| **PostgreSQL** | Full | — | Key-value only | Full | Embeddings required |
| **Redis** | Full (if persistent) | Full (if persistent) | — | Full | No |
| **File** | Full | Full | Key-value only | — | Embeddings required |
| **Vector** | Content only | Content only | Content only | Content only | — |

## Backend Selection Guide

### When to Use SQLite
- Development and testing environments
- Single-node deployments
- Low-concurrency workloads (< 100 ops/s)
- Embedded applications
- Prototyping and proof-of-concept

### When to Use PostgreSQL
- Production multi-user deployments
- Complex queries and full-text search
- ACID compliance requirements
- JSONB queries on document data
- High-concurrency (> 1000 ops/s)

### When to Use Redis
- Session caching and rate limiting
- Real-time features (pub/sub, streams)
- Distributed locks and counters
- Sub-millisecond latency requirements
- Temporary data with TTL

### When to Use Vector Store
- Semantic search on embeddings
- Similarity matching
- RAG (Retrieval-Augmented Generation)
- Document recommendation
- Image/content similarity

### When to Use File Storage
- Local/offline-first applications
- Simple key-value persistence
- Portable data across environments
- Backup and archival
- Development with minimal dependencies

### When to Use Composite
- Cache + primary database pattern
- High availability with failover
- Read-heavy workloads with cache layer
- Multi-region deployments
- Graceful degradation requirements

## Trade-off Summary

| Dimension | SQLite | PostgreSQL | Redis | Vector | File |
|-----------|--------|------------|-------|--------|------|
| Setup Complexity | Low | Medium | Low | Medium | Very Low |
| Operational Cost | None | High | Medium | Medium | None |
| Data Durability | High (WAL) | Very High | Configurable | High | High |
| Scalability | Limited | Horizontal (read replicas) | Cluster | Backend-dependent | None |
| Query Flexibility | Moderate | High | Low (key-based) | Vector similarity | Low |
| Memory Footprint | Low | Medium | High | High | Low |
| Network Dependency | None | Yes | Yes | Backend-dependent | None |
