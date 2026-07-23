# API Reference

## Class Hierarchy

```mermaid
classDiagram
    class BaseStorage {
        <<abstract>>
        +config: StorageConfig
        +stats: StorageStats
        +is_connected: bool
        +add_observer(observer: StorageObserver)
        +connect()* async
        +disconnect()* async
        +health_check()* async StorageStatus
        +get(key)* async StorageRecord
        +put(key, value, ttl, metadata)* async StorageRecord
        +delete(key)* async bool
        +exists(key)* async bool
        +list_keys(prefix, limit, cursor)* async QueryResult
        +get_many(keys) async List
        +put_many(items, ttl) async BatchResult
        +delete_many(keys) async BatchResult
        +query(filters, limit, offset, order_by, order_desc) async QueryResult
        +count(filters) async int
        +transaction() async StorageTransaction
    }

    class StorageTransaction {
        -_storage: BaseStorage
        -_operations: List~BatchOperation~
        -_committed: bool
        -_rolled_back: bool
        +is_active: bool
        +operation_count: int
        +get(key) async StorageRecord
        +put(key, value, ttl, metadata) async
        +delete(key) async
        +commit() async BatchResult
        +rollback() async
    }

    class StorageConfig {
        +storage_type: StorageType
        +backend: str
        +connection_string: str
        +host: str
        +port: int
        +database: str
        +username: str
        +password: str
        +max_connections: int
        +timeout_seconds: float
        +retry_count: int
        +retry_delay_seconds: float
        +enable_ssl: bool
        +options: Dict
        +to_dict() Dict
    }

    class StorageRecord {
        +key: str
        +value: Any
        +version: int
        +created_at: datetime
        +updated_at: datetime
        +expires_at: datetime
        +metadata: Dict
        +checksum: str
        +is_expired() bool
        +to_dict() Dict
    }

    class QueryFilter {
        +field: str
        +operator: str
        +value: Any
        +matches(record) bool
    }

    class QueryResult {
        +records: List~StorageRecord~
        +total_count: int
        +has_more: bool
        +cursor: str
        +query_time_ms: float
        +to_dict() Dict
    }

    class BatchOperation {
        +operation: str
        +key: str
        +value: Any
        +metadata: Dict
    }

    class BatchResult {
        +success_count: int
        +failure_count: int
        +errors: List
        +results: List
        +to_dict() Dict
    }

    class StorageStats {
        +total_records: int
        +total_size_bytes: int
        +total_reads: int
        +total_writes: int
        +total_deletes: int
        +total_queries: int
        +avg_read_latency_ms: float
        +avg_write_latency_ms: float
        +avg_query_latency_ms: float
        +error_count: int
        +last_error: str
        +last_error_time: datetime
        +to_dict() Dict
    }

    class StorageObserver {
        <<interface>>
        +on_write(key, value) void
        +on_read(key) void
        +on_delete(key) void
        +on_error(error) void
    }

    BaseStorage --> StorageConfig
    BaseStorage --> StorageStats
    BaseStorage --> StorageObserver
    BaseStorage --> StorageTransaction
    StorageTransaction --> BatchOperation
    StorageTransaction --> BatchResult
```

## Core Types

### StorageType

```python
class StorageType(Enum):
    KEY_VALUE = "key_value"    # Simple key-value pairs
    DOCUMENT = "document"      # JSON documents with nested queries
    VECTOR = "vector"          # Embedding-based similarity search
    RELATIONAL = "relational"  # SQL with joins and relations
    CACHE = "cache"            # High-speed ephemeral storage
```

### StorageStatus

```python
class StorageStatus(Enum):
    HEALTHY = "healthy"      # Backend fully operational
    DEGRADED = "degraded"    # Partially operational (e.g., read-only)
    UNHEALTHY = "unhealthy"  # Not operational
    UNKNOWN = "unknown"      # Status not yet checked
```

### TransactionIsolation

```python
class TransactionIsolation(Enum):
    READ_UNCOMMITTED = "read_uncommitted"
    READ_COMMITTED = "read_committed"
    REPEATABLE_READ = "repeatable_read"
    SERIALIZABLE = "serializable"
```

## Method Signatures

### Connection Management

```python
async def connect() -> None
    """Establish connection to the storage backend.
    
    Raises:
        StorageConnectionError: If connection fails after retries.
    """

async def disconnect() -> None
    """Gracefully close the connection and release resources."""

async def health_check() -> StorageStatus
    """Check backend health without throwing exceptions.
    
    Returns:
        StorageStatus indicating current health.
    """
```

### CRUD Operations

```python
async def get(key: str) -> Optional[StorageRecord]
    """Retrieve a record by key.
    
    Args:
        key: The unique identifier for the record.
    
    Returns:
        StorageRecord if found and not expired, None otherwise.
    
    Raises:
        StorageError: If the backend fails unexpectedly.
    """

async def put(
    key: str,
    value: Any,
    ttl_seconds: Optional[float] = None,
    metadata: Optional[Dict[str, Any]] = None,
) -> StorageRecord
    """Store a record, creating or updating it.
    
    Args:
        key: The unique identifier.
        value: The data to store (must be JSON-serializable).
        ttl_seconds: Time-to-live in seconds. None means no expiry.
        metadata: Optional key-value pairs attached to the record.
    
    Returns:
        The created/updated StorageRecord with version incremented.
    
    Raises:
        StorageConflictError: If optimistic concurrency check fails.
    """

async def delete(key: str) -> bool
    """Remove a record by key.
    
    Args:
        key: The record to delete.
    
    Returns:
        True if the record existed and was deleted, False otherwise.
    """

async def exists(key: str) -> bool
    """Check if a record exists (without retrieving it).
    
    Args:
        key: The record to check.
    
    Returns:
        True if the record exists and is not expired.
    """
```

### Batch Operations

```python
async def get_many(keys: List[str]) -> List[Optional[StorageRecord]]
    """Retrieve multiple records efficiently.
    
    Args:
        keys: List of record identifiers.
    
    Returns:
        List aligned with input keys. None for missing/expired records.
    """

async def put_many(
    items: Dict[str, Any],
    ttl_seconds: Optional[float] = None,
) -> BatchResult
    """Store multiple records in a single batch.
    
    Args:
        items: Mapping of key → value.
        ttl_seconds: Shared TTL for all items.
    
    Returns:
        BatchResult with success/failure counts and errors.
    """

async def delete_many(keys: List[str]) -> BatchResult
    """Delete multiple records in a single batch.
    
    Args:
        keys: List of record identifiers to delete.
    
    Returns:
        BatchResult with success/failure counts and errors.
    """
```

### Query Operations

```python
async def query(
    filters: Optional[List[QueryFilter]] = None,
    limit: int = 100,
    offset: int = 0,
    order_by: Optional[str] = None,
    order_desc: bool = False,
) -> QueryResult
    """Execute a filtered query against stored records.
    
    Args:
        filters: List of QueryFilter conditions (AND logic).
        limit: Maximum records to return.
        offset: Skip first N records (for pagination).
        order_by: Field name to sort by.
        order_desc: If True, sort descending.
    
    Returns:
        QueryResult with matching records, total count, and pagination info.
    """

async def list_keys(
    prefix: str = "",
    limit: int = 100,
    cursor: Optional[str] = None,
) -> QueryResult
    """List keys with optional prefix filtering and cursor pagination.
    
    Args:
        prefix: Filter keys starting with this string.
        limit: Maximum keys to return.
        cursor: Cursor from previous query for keyset pagination.
    
    Returns:
        QueryResult with StorageRecords and pagination cursor.
    """

async def count(filters: Optional[List[QueryFilter]] = None) -> int
    """Count records matching optional filters.
    
    Args:
        filters: Optional filter conditions.
    
    Returns:
        Total matching record count.
    """
```

## Query Filter Operators

| Operator | Description | Example |
|----------|-------------|---------|
| `eq` | Equal | `QueryFilter("status", "eq", "active")` |
| `ne` | Not equal | `QueryFilter("status", "ne", "deleted")` |
| `gt` | Greater than | `QueryFilter("score", "gt", 0.8)` |
| `gte` | Greater than or equal | `QueryFilter("score", "gte", 0.8)` |
| `lt` | Less than | `QueryFilter("count", "lt", 100)` |
| `lte` | Less than or equal | `QueryFilter("count", "lte", 100)` |
| `in` | Value in list | `QueryFilter("type", "in", ["a", "b"])` |
| `contains` | Substring match | `QueryFilter("name", "contains", "test")` |
| `startswith` | Prefix match | `QueryFilter("name", "startswith", "user_")` |
| `endswith` | Suffix match | `QueryFilter("email", "endswith", "@co.com")` |
| `regex` | Regex match | `QueryFilter("name", "regex", "^[A-Z].*")` |

## Transaction API

```python
async with storage.transaction() as tx:
    # Buffer operations
    await tx.put("account_a", {"balance": 900})
    await tx.put("account_b", {"balance": 1100})
    await tx.delete("temp_key")
    
    # Execute all atomically
    result = await tx.commit()
    # result.success_count == 3
```

```python
tx = await storage.transaction()
await tx.put("key1", "value1")
await tx.put("key2", "value2")
# Discard all operations without executing
await tx.rollback()
```

## Observer Protocol

```python
class StorageObserver(Protocol):
    def on_write(self, key: str, value: Any) -> None:
        """Called after a successful write."""
    
    def on_read(self, key: str) -> None:
        """Called after a successful read."""
    
    def on_delete(self, key: str) -> None:
        """Called after a successful delete."""
    
    def on_error(self, error: Exception) -> None:
        """Called when any storage operation fails."""
```

Usage:

```python
class MetricsCollector:
    def on_write(self, key: str, value: Any) -> None:
        counter.inc("storage_writes")
    
    def on_read(self, key: str) -> None:
        counter.inc("storage_reads")
    
    def on_error(self, error: Exception) -> None:
        counter.inc("storage_errors")
        logger.error("Storage error: %s", error)

storage.add_observer(MetricsCollector())
```

## Exception Hierarchy

```mermaid
classDiagram
    class Exception {
    }
    class StorageError {
        +backend: str
        +cause: Exception
    }
    class StorageConnectionError {
    }
    class StorageTimeoutError {
    }
    class StorageNotFoundError {
    }
    class StorageConflictError {
    }
    Exception <|-- StorageError
    StorageError <|-- StorageConnectionError
    StorageError <|-- StorageTimeoutError
    StorageError <|-- StorageNotFoundError
    StorageError <|-- StorageConflictError
```

## Usage Examples

### Basic CRUD

```python
from src.storage.sqlite import SQLiteStorage

storage = SQLiteStorage(db_path="./data/app.db")
await storage.connect()

# Create
record = await storage.put("user:1", {"name": "Alice", "email": "alice@example.com"})

# Read
record = await storage.get("user:1")
print(record.value)  # {"name": "Alice", "email": "alice@example.com"}
print(record.version)  # 1

# Update
record = await storage.put("user:1", {"name": "Alice Smith", "email": "alice@example.com"})
print(record.version)  # 2

# Delete
deleted = await storage.delete("user:1")  # True

await storage.disconnect()
```

### Querying

```python
from src.storage.base import QueryFilter

# Find active users with high scores
filters = [
    QueryFilter("status", "eq", "active"),
    QueryFilter("score", "gte", 0.8),
]
result = await storage.query(filters=filters, limit=20, order_by="score", order_desc=True)

for record in result.records:
    print(f"{record.key}: {record.value}")

if result.has_more:
    next_result = await storage.query(filters=filters, limit=20, offset=20)
```

### Transactions

```python
async with await storage.transaction() as tx:
    account_a = await tx.get("account:a")
    account_b = await tx.get("account:b")
    
    await tx.put("account:a", {"balance": account_a.value["balance"] - 100})
    await tx.put("account:b", {"balance": account_b.value["balance"] + 100})
    
    result = await tx.commit()
    assert result.failure_count == 0
```
