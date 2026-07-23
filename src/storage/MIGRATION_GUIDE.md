# Migration Guide

## Migration Process Overview

```mermaid
flowchart TD
    A[Start Migration] --> B[Pre-Migration Assessment]
    B --> C{Source & Target Backends}
    C --> D[Schema Analysis]
    C --> E[Data Volume Estimation]
    C --> F[Compatibility Check]
    D --> G[Generate Migration Plan]
    E --> G
    F --> G
    G --> H[Create Backup]
    H --> I{Zero-Downtime Required?}
    I -->|Yes| J[Dual-Write Phase]
    I -->|No| K[Direct Migration]
    J --> L[Sync Existing Data]
    L --> M[Verify Consistency]
    M --> N[Switch Read Traffic]
    N --> O[Stop Writes to Source]
    O --> P[Final Sync]
    K --> Q[Stop Source Writes]
    Q --> R[Export Data]
    R --> S[Import to Target]
    S --> T[Integrity Check]
    P --> U[Post-Migration Validation]
    T --> U
    U --> V{Validation Passed?}
    V -->|Yes| W[Complete Migration]
    V -->|No| X[Rollback]
    X --> Y[Analyze Failure]
    Y --> Z[Fix & Retry]
    Z --> A

    style A fill:#4a9eff,color:#fff
    style W fill:#27ae60,color:#fff
    style X fill:#e74c3c,color:#fff
```

## Pre-Migration Checklist

```mermaid
flowchart LR
    subgraph Assessment
        A1[Identify Source Backend]
        A2[Identify Target Backend]
        A3[Document Data Schema]
        A4[Estimate Data Volume]
    end

    subgraph Preparation
        B1[Create Full Backup]
        B2[Test Migration on Staging]
        B3[Document Rollback Steps]
        B4[Notify Stakeholders]
    end

    subgraph Validation
        C1[Define Success Criteria]
        C2[Prepare Integrity Checks]
        C3[Set Up Monitoring]
        C4[Plan Rollback Window]
    end

    A1 --> A2 --> A3 --> A4
    A4 --> B1 --> B2 --> B3 --> B4
    B4 --> C1 --> C2 --> C3 --> C4
```

## Zero-Downtime Migration Pattern

```mermaid
sequenceDiagram
    participant App as Application
    participant MW as Migration Wrapper
    participant Src as Source Backend
    participant Tgt as Target Backend

    Note over MW: Phase 1: Dual-Write Setup
    MW->>Src: Enable read + write
    MW->>Tgt: Enable write-only

    Note over App,MW: Phase 2: Dual-Write Active
    App->>MW: write(key, value)
    MW->>Src: write(key, value)
    MW->>Tgt: write(key, value)
    MW-->>App: Success

    Note over App,MW: Phase 3: Backfill Existing Data
    loop For each record in Source
        MW->>Src: read(key)
        MW->>Tgt: write(key, value)
    end

    Note over MW: Phase 4: Verify Consistency
    MW->>Src: count()
    MW->>Tgt: count()
    Note over MW: Compare counts

    Note over MW: Phase 5: Switch Reads
    MW->>Tgt: Enable read + write
    MW->>Src: Read-only (fallback)

    Note over MW: Phase 6: Decommission Source
    MW->>Src: Disable writes
    Note over MW: Source now idle
```

## Data Integrity Verification

```mermaid
flowchart TD
    A[Run Integrity Checks] --> B[Record Count Comparison]
    B --> C{Counts Match?}
    C -->|No| D[Investigate Missing Records]
    C -->|Yes| E[Sample-Based Deep Check]
    D --> F[Re-sync Missing Records]
    E --> G[Select Random 10% of Keys]
    G --> H[Compare Source vs Target Values]
    H --> I{All Match?}
    I -->|No| J[Identify Corrupted Records]
    I -->|Yes| K[Checksum Verification]
    J --> L[Re-sync Corrupted Records]
    L --> K
    K --> M[Compare Checksums]
    M --> N{Checksums Match?}
    N -->|No| O[Re-migrate Affected Records]
    N -->|Yes| P[Integrity Check Passed]
    O --> P

    style P fill:#27ae60,color:#fff
    style D fill:#e74c3c,color:#fff
    style J fill:#e74c3c,color:#fff
    style O fill:#e67e22,color:#fff
```

### Integrity Check Implementation

```python
async def verify_integrity(source: BaseStorage, target: BaseStorage) -> dict:
    """Compare source and target backends for data integrity."""
    source_result = await source.list_keys(limit=100000)
    target_result = await target.list_keys(limit=100000)
    
    source_keys = {r.key for r in source_result.records}
    target_keys = {r.key for r in target_result.records}
    
    missing_in_target = source_keys - target_keys
    extra_in_target = target_keys - source_keys
    common_keys = source_keys & target_keys
    
    value_mismatches = []
    for key in list(common_keys)[:1000]:  # Sample check
        src_rec = await source.get(key)
        tgt_rec = await target.get(key)
        if src_rec and tgt_rec:
            if src_rec.value != tgt_rec.value:
                value_mismatches.append(key)
    
    return {
        "source_count": len(source_keys),
        "target_count": len(target_keys),
        "missing_in_target": list(missing_in_target),
        "extra_in_target": list(extra_in_target),
        "value_mismatches": value_mismatches,
        "passed": (
            len(missing_in_target) == 0
            and len(extra_in_target) == 0
            and len(value_mismatches) == 0
        ),
    }
```

## Rollback Procedures

```mermaid
flowchart TD
    A[Rollback Triggered] --> B{Migration Phase?}
    B -->|Pre-Switch| C[Stop Migration Wrapper]
    C --> D[Disable Target Writes]
    D --> E[Restore Source Writes]
    E --> F[Verify Source Health]
    F --> G[Rollback Complete]

    B -->|Post-Switch| H[Stop Target Writes]
    H --> I[Disable Target Reads]
    I --> J[Enable Source Reads]
    J --> K[Enable Source Writes]
    K --> L{Target Has New Writes?}
    L -->|Yes| M[Sync New Data Back]
    L -->|No| N[Rollback Complete]
    M --> O[Verify Consistency]
    O --> N

    B -->|Post-Decommission| P[Restore Source from Backup]
    P --> Q[Replay Any Logs]
    Q --> R[Verify Data Completeness]
    R --> S[Point Application to Source]
    S --> T[Rollback Complete]

    style G fill:#27ae60,color:#fff
    style N fill:#27ae60,color:#fff
    style T fill:#27ae60,color:#fff
```

### Rollback Decision Matrix

| Condition | Action | Risk Level |
|-----------|--------|------------|
| Data count mismatch < 1% | Log warning, continue | Low |
| Data count mismatch 1–5% | Pause, investigate | Medium |
| Data count mismatch > 5% | Immediate rollback | High |
| Value corruption detected | Rollback + audit | High |
| Target backend unhealthy | Failover to source | Medium |
| Network partition | Hold off, retry | Low |

## Migration Configurations

### SQLite → PostgreSQL

```python
from src.storage.sqlite import SQLiteStorage
from src.storage.postgres import PostgresStorage
from src.storage.migration import MigrationManager

source = SQLiteStorage(db_path="./data/legacy.db")
target = PostgresStorage(config=StorageConfig(
    storage_type=StorageType.RELATIONAL,
    backend="postgresql",
    host="db.example.com",
    port=5432,
    database="production",
    username="admin",
    password="secret",
))

manager = MigrationManager(source=source, target=target)
await manager.migrate(batch_size=500, verify_integrity=True)
```

### Redis → Composite (Redis + PostgreSQL)

```python
from src.storage.redis import RedisStorage
from src.storage.postgres import PostgresStorage
from src.storage.composite import CompositeStorage

cache = RedisStorage(key_prefix="app:")
primary = PostgresStorage()

composite = CompositeStorage(
    backends=[cache, primary],
    strategy=RoutingStrategy.READ_CACHE_WRITE_THROUGH,
    cache_ttl=3600,
)

# Migrate Redis data to PostgreSQL as primary
migration = MigrationManager(source=redis_source, target=primary)
await migration.migrate()
```

### File → SQLite

```python
from src.storage.file import FileStorage
from src.storage.sqlite import SQLiteStorage
from src.storage.migration import MigrationManager

source = FileStorage(base_path="./data/files")
target = SQLiteStorage(db_path="./data/migrated.db")

manager = MigrationManager(source=source, target=target)
await manager.migrate(batch_size=1000)
```

## Performance Tuning for Large Migrations

| Data Volume | Recommended Batch Size | Parallelism | Estimated Time |
|-------------|----------------------|-------------|----------------|
| < 10K records | 1000 | 1 | < 30 seconds |
| 10K–100K records | 500 | 2 | 1–5 minutes |
| 100K–1M records | 200 | 4 | 10–30 minutes |
| 1M–10M records | 100 | 8 | 1–4 hours |
| > 10M records | 50 | 16+ | 4+ hours |

## Post-Migration Checklist

- [ ] Record counts match between source and target
- [ ] Sample-based value comparison passed (10% random sample)
- [ ] Checksum verification passed
- [ ] Application reads return correct data
- [ ] Application writes persist correctly
- [ ] Query performance meets SLA
- [ ] Health checks pass on new backend
- [ ] Monitoring dashboards updated
- [ ] Source backend decommissioned (after grace period)
- [ ] Backup of source retained per retention policy
- [ ] Migration documented in runbook
