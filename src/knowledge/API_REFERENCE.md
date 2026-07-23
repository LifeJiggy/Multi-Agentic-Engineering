# Knowledge API Reference

## Overview

The Knowledge API provides a comprehensive interface for managing knowledge entries, performing searches, traversing knowledge graphs, and executing complex queries across the knowledge base.

## API Class Diagram

```mermaid
classDiagram
    class KnowledgeAPI {
        +KnowledgeConfig config
        +KnowledgeStore store
        +KnowledgeIndexer indexer
        +KnowledgeRetriever retriever
        +KnowledgeUpdater updater
        +KnowledgeGraph graph
        +create_entry(data: dict) KnowledgeEntry
        +get_entry(entry_id: str) KnowledgeEntry
        +update_entry(entry_id: str, data: dict) KnowledgeEntry
        +delete_entry(entry_id: str) bool
        +search(query: str, options: SearchOptions) SearchResult
        +get_related(entry_id: str, options: RelatedOptions) List~KnowledgeEntry~
        +traverse_graph(start_id: str, options: TraverseOptions) GraphResult
        +execute_query(query: KnowledgeQuery) QueryResult
        +bulk_operation(operations: List~Operation~) BulkResult
        +export_knowledge(format: ExportFormat) ExportResult
        +import_knowledge(data: ImportData) ImportResult
        +get_statistics() KnowledgeStats
        +validate_entry(data: dict) ValidationResult
    }

    class SearchOptions {
        +KnowledgeType type_filter
        +float min_confidence
        +int max_results
        +str sort_by
        +bool include_related
        +dict metadata_filters
        +SearchOptionsBuilder builder()
    }

    class RelatedOptions {
        +int depth
        +List~str~ relation_types
        +float min_weight
        +bool bidirectional
        +int max_results
        +RelatedOptionsBuilder builder()
    }

    class TraverseOptions {
        +TraverseAlgorithm algorithm
        +int max_depth
        +str direction
        +List~str~ node_types
        +List~str~ edge_types
        +TraverseOptionsBuilder builder()
    }

    class KnowledgeQuery {
        +str query_text
        +List~QueryClause~ clauses
        +List~QueryParameter~ parameters
        +str return_fields
        +int limit
        +int offset
        +str order_by
        +QueryResult execute()
    }

    class QueryClause {
        +str field
        +str operator
        +str value
        +str logical_connective
    }

    class QueryParameter {
        +str name
        +str type
        +str value
        +bool required
    }

    class SearchResult {
        +List~SearchResultItem~ items
        +int total_count
        +float query_time_ms
        +dict facets
        +str next_token
    }

    class SearchResultItem {
        +KnowledgeEntry entry
        +float score
        +List~str~ highlights
        +dict explanation
    }

    class GraphResult {
        +List~GraphNode~ nodes
        +List~GraphEdge~ edges
        +List~GraphPath~ paths
        +dict metrics
    }

    class QueryResult {
        +List~dict~ records
        +int total_count
        +List~str~ columns
        +float execution_time_ms
        +dict query_plan
    }

    class BulkResult {
        +int success_count
        +int failure_count
        +List~OperationResult~ results
        +List~str~ errors
    }

    class ExportResult {
        +str format
        +bytes data
        +int entry_count
        +str filename
        +dict metadata
    }

    class ImportResult {
        +int imported_count
        +int skipped_count
        +int updated_count
        +List~str~ warnings
        +dict statistics
    }

    class KnowledgeStats {
        +int total_entries
        +dict entries_by_type
        +int total_relations
        +int graph_nodes
        +int graph_edges
        +float avg_confidence
        +datetime last_updated
    }

    class ValidationResult {
        +bool is_valid
        +List~ValidationError~ errors
        +List~ValidationWarning~ warnings
    }
```

## Method Signatures

### Entry Management

```python
class KnowledgeAPI:
    def create_entry(self, data: dict) -> KnowledgeEntry:
        """
        Create a new knowledge entry.
        
        Args:
            data: Dictionary containing:
                - name (str): Entry name
                - type (KnowledgeType): Knowledge type
                - content (str): Entry content
                - metadata (dict): Additional metadata
                - confidence (float): Confidence score (0-1)
        
        Returns:
            KnowledgeEntry: Created entry with assigned ID
        
        Raises:
            ValidationError: If data is invalid
            DuplicateError: If entry already exists
        """
        pass

    def get_entry(self, entry_id: str) -> KnowledgeEntry:
        """
        Retrieve a knowledge entry by ID.
        
        Args:
            entry_id: Unique identifier
        
        Returns:
            KnowledgeEntry: Requested entry
        
        Raises:
            NotFoundError: If entry doesn't exist
        """
        pass

    def update_entry(self, entry_id: str, data: dict) -> KnowledgeEntry:
        """
        Update an existing knowledge entry.
        
        Args:
            entry_id: Entry to update
            data: Fields to update
        
        Returns:
            KnowledgeEntry: Updated entry
        
        Raises:
            NotFoundError: If entry doesn't exist
            ValidationError: If update data is invalid
        """
        pass

    def delete_entry(self, entry_id: str) -> bool:
        """
        Delete a knowledge entry.
        
        Args:
            entry_id: Entry to delete
        
        Returns:
            bool: True if deleted successfully
        
        Raises:
            NotFoundError: If entry doesn't exist
            DependencyError: If entry has dependent relations
        """
        pass
```

### Search Operations

```python
    def search(self, query: str, options: SearchOptions = None) -> SearchResult:
        """
        Search knowledge entries.
        
        Args:
            query: Search query string
            options: Search configuration:
                - type_filter: Filter by KnowledgeType
                - min_confidence: Minimum confidence threshold
                - max_results: Maximum results to return
                - sort_by: Sort field (relevance, confidence, date)
                - include_related: Include related entries
                - metadata_filters: Filter by metadata
        
        Returns:
            SearchResult: Matching entries with scores
        """
        pass

    def get_related(self, entry_id: str, options: RelatedOptions = None) -> List[KnowledgeEntry]:
        """
        Get entries related to a given entry.
        
        Args:
            entry_id: Source entry
            options: Relation options:
                - depth: Traversal depth (default: 1)
                - relation_types: Filter by relation type
                - min_weight: Minimum relation weight
                - bidirectional: Include both directions
                - max_results: Maximum results
        
        Returns:
            List[KnowledgeEntry]: Related entries
        """
        pass
```

### Graph Operations

```python
    def traverse_graph(
        self, 
        start_id: str, 
        options: TraverseOptions = None
    ) -> GraphResult:
        """
        Traverse the knowledge graph from a starting node.
        
        Args:
            start_id: Starting node ID
            options: Traversal options:
                - algorithm: BFS, DFS, or Dijkstra
                - max_depth: Maximum traversal depth
                - direction: forward, backward, or both
                - node_types: Filter by node types
                - edge_types: Filter by edge types
        
        Returns:
            GraphResult: Traversed nodes and edges
        """
        pass

    def find_path(
        self, 
        source_id: str, 
        target_id: str, 
        max_depth: int = 10
    ) -> List[str]:
        """
        Find shortest path between two knowledge entries.
        
        Args:
            source_id: Source node
            target_id: Target node
            max_depth: Maximum path length
        
        Returns:
            List[str]: Path of node IDs
        
        Raises:
            NotFoundError: If no path exists
        """
        pass

    def get_subgraph(
        self, 
        node_ids: List[str], 
        include_edges: bool = True
    ) -> GraphResult:
        """
        Extract a subgraph containing specified nodes.
        
        Args:
            node_ids: Nodes to include
            include_edges: Include edges between nodes
        
        Returns:
            GraphResult: Extracted subgraph
        """
        pass
```

## Query Syntax

### Basic Query

```python
# Simple text search
results = api.search("machine learning algorithms")

# With filters
from knowledge.base import KnowledgeType, SearchOptions

options = SearchOptions(
    type_filter=KnowledgeType.CONCEPT,
    min_confidence=0.8,
    max_results=50,
    sort_by="relevance"
)
results = api.search("neural networks", options)
```

### Advanced Query

```python
from knowledge.base import KnowledgeQuery, QueryClause

query = KnowledgeQuery(
    query_text="deep learning",
    clauses=[
        QueryClause(field="type", operator="eq", value="CONCEPT"),
        QueryClause(field="confidence", operator="gte", value="0.7"),
        QueryClause(field="metadata.domain", operator="eq", value="AI"),
    ],
    parameters=[
        {"name": "min_year", "type": "int", "value": "2020"}
    ],
    return_fields=["id", "name", "content", "confidence"],
    limit=100,
    order_by="confidence DESC"
)
results = api.execute_query(query)
```

### Graph Query

```python
# Traverse from a concept to related facts
traverse_options = TraverseOptions(
    algorithm="BFS",
    max_depth=3,
    direction="forward",
    node_types=["CONCEPT", "FACT"],
    edge_types=["DEFINES", "SUPPORTS"]
)
graph_result = api.traverse_graph("concept_ai", traverse_options)

# Find path between two entries
path = api.find_path("concept_ml", "fact_neural_network")

# Extract subgraph
subgraph = api.get_subgraph(
    ["concept_ml", "concept_dl", "fact_nn"],
    include_edges=True
)
```

## Graph Traversal Operations

```mermaid
flowchart TD
    subgraph "BFS Traversal"
        BFS_START[BFS Start] --> BFS_Q[Initialize Queue]
        BFS_Q --> BFS_VISIT[Visit Node]
        BFS_VISIT --> BFS_NEIGH[Get Neighbors]
        BFS_NEIGH --> BFS_ADD[Add to Queue]
        BFS_ADD --> BFS_CHECK{Queue Empty?}
        BFS_CHECK -->|No| BFS_VISIT
        BFS_CHECK -->|Yes| BFS_DONE[BFS Complete]
    end

    subgraph "DFS Traversal"
        DFS_START[DFS Start] --> DFS_PUSH[Push to Stack]
        DFS_PUSH --> DFS_VISIT[Visit Node]
        DFS_VISIT --> DFS_NEIGH[Get Neighbors]
        DFS_NEIGH --> DFS_PUSH
        DFS_VISIT --> DFS_POP[Pop from Stack]
        DFS_POP --> DFS_CHECK{Stack Empty?}
        DFS_CHECK -->|No| DFS_VISIT
        DFS_CHECK -->|Yes| DFS_DONE[DFS Complete]
    end

    subgraph "Dijkstra"
        DIJ_START[Dijkstra Start] --> DIJ_INIT[Initialize Distances]
        DIJ_INIT --> DIJ_SELECT[Select Min Distance]
        DIJ_SELECT --> DIJ_RELAX[Relax Edges]
        DIJ_RELAX --> DIJ_CHECK{All Visited?}
        DIJ_CHECK -->|No| DIJ_SELECT
        DIJ_CHECK -->|Yes| DIJ_DONE[Dijkstra Complete]
    end
```

## Error Handling

```python
from knowledge.base import (
    KnowledgeError,
    ValidationError,
    NotFoundError,
    DuplicateError,
    DependencyError,
    GraphError
)

try:
    entry = api.create_entry({
        "name": "New Concept",
        "type": KnowledgeType.CONCEPT,
        "content": "Definition here"
    })
except ValidationError as e:
    print(f"Validation failed: {e.errors}")
except DuplicateError as e:
    print(f"Entry already exists: {e.existing_id}")
except KnowledgeError as e:
    print(f"Knowledge error: {e.message}")
```

## Rate Limiting

```python
# API includes built-in rate limiting
# Default: 100 requests/minute, 1000 requests/hour

from knowledge.base import RateLimitConfig

config = RateLimitConfig(
    requests_per_minute=100,
    requests_per_hour=1000,
    burst_size=20
)
api = KnowledgeAPI(config=config)

# Check rate limit status
status = api.get_rate_limit_status()
print(f"Remaining: {status.remaining}/min")
```

## Pagination

```python
# Search results support pagination
from knowledge.base import SearchOptions

options = SearchOptions(
    max_results=25,
    sort_by="relevance"
)

# First page
page1 = api.search("query", options)

# Next page using token
options.page_token = page1.next_token
page2 = api.search("query", options)

# Or use offset-based pagination
options.offset = 50
options.max_results = 25
page3 = api.search("query", options)
```

## Bulk Operations

```python
from knowledge.base import BulkOperation, OperationType

operations = [
    BulkOperation(
        type=OperationType.CREATE,
        data={"name": "Entry 1", "type": "CONCEPT", "content": "..."}
    ),
    BulkOperation(
        type=OperationType.UPDATE,
        entry_id="existing_id",
        data={"content": "Updated content"}
    ),
    BulkOperation(
        type=OperationType.DELETE,
        entry_id="to_delete_id"
    )
]

result = api.bulk_operation(operations)
print(f"Success: {result.success_count}, Failed: {result.failure_count}")
```

## Export/Import

```python
from knowledge.base import ExportFormat, ImportData

# Export all knowledge
export = api.export_knowledge(ExportFormat.JSON)
with open("knowledge_export.json", "wb") as f:
    f.write(export.data)

# Export as RDF
rdf_export = api.export_knowledge(ExportFormat.RDF)

# Import from file
import_data = ImportData(
    format=ExportFormat.JSON,
    data=open("knowledge_export.json", "rb").read(),
    merge_strategy="update"  # or "replace", "skip"
)
result = api.import_knowledge(import_data)
print(f"Imported: {result.imported_count}")
```
