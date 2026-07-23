# RAG Pipeline Guide

## Overview

Retrieval-Augmented Generation (RAG) supplements LLM responses with contextually relevant
information from external knowledge sources. This guide covers the full pipeline from
document ingestion through chunking, embedding, retrieval, reranking, and context assembly.

---

## End-to-End Pipeline

```mermaid
flowchart TD
    subgraph Ingestion["1. Document Ingestion"]
        Doc["Raw Documents"]
        Preprocess["Text Cleaning<br/>(HTML strip, normalize)"]
        Meta["Metadata Extraction<br/>(title, date, source)"]
        Doc --> Preprocess --> Meta
    end

    subgraph Chunking["2. Text Chunking"]
        Strategy{"Chunk Strategy"}
        Fixed["Fixed-size<br/>chunking"]
        Semantic["Semantic<br/>chunking"]
        Recursive["Recursive<br/>character split"]
        DocStructured["Document-structure<br/>aware"]
        Strategy --> Fixed
        Strategy --> Semantic
        Strategy --> Recursive
        Strategy --> DocStructured
        Overlap["Add overlap<br/>(10-20% of chunk)"]
        Fixed --> Overlap
        Semantic --> Overlap
        Recursive --> Overlap
        DocStructured --> Overlap
        Chunks["Chunks + IDs"]
        Overlap --> Chunks
    end

    subgraph Embedding["3. Embedding"]
        Batch["Batch chunks"]
        Model["Embedding Model<br/>(e.g. text-embedding-3)"]
        Vectors["Embedding Vectors<br/>(1536-d)"]
        Batch --> Model --> Vectors
    end

    subgraph Indexing["4. Index Storage"]
        VectorStore["Vector Store<br/>(FAISS / Qdrant / Chroma)"]
        MetadataIndex["Metadata Index<br/>(filterable fields)"]
        Vectors --> VectorStore
        Meta --> MetadataIndex
    end

    subgraph QueryProcessing["5. Query Processing"]
        Q["User Query"]
        QEmbed["Embed Query"]
        QExtract["Extract Keywords"]
        QExpand["Query Expansion<br/>(optional)"]
        Q --> QEmbed
        Q --> QExtract
        Q --> QExpand
    end

    subgraph Retrieval["6. Retrieval"]
        SemanticRet["Semantic Search<br/>(ANN vector lookup)"]
        KeywordRet["Keyword Search<br/>(BM25 / inverted index)"]
        HybridMerge["Hybrid Merge<br/>(weighted fusion)"]
        QEmbed --> SemanticRet
        QExtract --> KeywordRet
        SemanticRet --> HybridMerge
        KeywordRet --> HybridMerge
    end

    subgraph Reranking["7. Reranking"]
        CrossEncoder["Cross-encoder<br/>reranker"]
        ScoreFilter["Score threshold<br/>filtering"]
        TopK["Top-K selection"]
        HybridMerge --> CrossEncoder
        CrossEncoder --> ScoreFilter
        ScoreFilter --> TopK
    end

    subgraph Assembly["8. Context Assembly"]
        Format["Format chunks<br/>with metadata"]
        Truncate["Token-budget<br/>truncation"]
        Dedup["Cross-source<br/>deduplication"]
        TopK --> Format --> Truncate --> Dedup
    end

    Meta --> Chunks
    Chunks --> Embedding
    Embedding --> Indexing
    QueryProcessing --> Retrieval
    Retrieval --> Reranking
    Reranking --> Assembly
```

---

## Chunking Strategies

### Fixed-Size Chunking

```mermaid
flowchart LR
    Doc["Full Document<br/>10K tokens"] --> Split["Split every 512 tokens"]
    Split --> C1["Chunk 1<br/>0-512"] 
    Split --> C2["Chunk 2<br/>512-1024"]
    Split --> C3["Chunk 3<br/>1024-1536"]
    Split --> CN["Chunk N<br/>..."]
```

**When to use**: Uniform documents (articles, reports), simple implementation.
**Config**: `chunk_size=512`, `overlap=50` (10%).

### Semantic Chunking

```mermaid
flowchart LR
    Doc["Full Document"] --> Embed["Embed each sentence"]
    Embed --> Compare["Compare adjacent<br/>embedding similarity"]
    Compare -->|"Similarity < threshold"| Split["Insert chunk boundary"]
    Compare -->|"Similarity >= threshold"| Merge["Merge into same chunk"]
    Split --> Chunks["Semantically coherent chunks"]
    Merge --> Chunks
```

**When to use**: Topic-shifting documents, mixed content.
**Config**: `similarity_threshold=0.7`, `min_chunk=100`, `max_chunk=1000`.

### Recursive Character Splitting

```mermaid
flowchart TD
    Doc["Full Document"] --> Try1{"Split by<br/>paragraph?"}
    Try1 -->|"Chunks OK"| Done["Done"]
    Try1 -->|"Still too large"| Try2{"Split by<br/>sentence?"}
    Try2 -->|"Chunks OK"| Done
    Try2 -->|"Still too large"| Try3{"Split by<br/>word?"}
    Try3 --> Done
```

**When to use**: General-purpose, respects natural boundaries.

### Document-Structure-Aware Chunking

```mermaid
flowchart LR
    Doc["Structured Doc<br/>(MD/HTML/JSON)"] --> Parse["Parse structure<br/>(headings, lists, tables)"]
    Parse --> Section["Extract sections<br/>as primary units"]
    Section --> Oversized{"Section > max?"}
    Oversized -->|"Yes"| SubSplit["Sub-split with<br/>recursive strategy"]
    Oversized -->|"No"| Keep["Keep as chunk"]
    SubSplit --> Chunks
    Keep --> Chunks
```

**When to use**: Markdown, HTML, code, structured data.

---

## Chunk Overlap

Overlap ensures semantic continuity across chunk boundaries:

```mermaid
flowchart LR
    subgraph WithoutOverlap["Without Overlap"]
        A1["Chunk A<br/>...end of A"]
        B1["Chunk B<br/>start of B..."]
    end

    subgraph WithOverlap["With Overlap (20%)"]
        A2["Chunk A<br/>...overlap<br/>end of A"]
        B2["Chunk B<br/>overlap<br/>start of B..."]
    end

    style WithOverlap fill:#1a472a,stroke:#2d5
```

**Overlap sizing guide**:
- 5-10%: Fast retrieval, minimal redundancy
- 10-20%: Good balance for most use cases
- 20-30%: Maximum recall, higher storage

---

## Embedding Models

| Model | Dimensions | Max Tokens | Speed | Quality |
|-------|-----------|------------|-------|---------|
| text-embedding-3-small | 1536 | 8191 | Fast | Good |
| text-embedding-3-large | 3072 | 8191 | Medium | Excellent |
| nomic-embed-text | 768 | 8192 | Fast | Good |
| BGE-large-en | 1024 | 512 | Fast | Good |
| E5-large-v2 | 1024 | 512 | Fast | Very Good |

```mermaid
flowchart TD
    Query["Query Text"] --> Tokenize["Tokenize<br/>(model-specific)"]
    Tokenize --> Forward["Forward pass<br/>through embedding model"]
    Forward --> Pool["Pooling<br/>(mean / CLS)"]
    Pool --> Normalize["L2 Normalize<br/>unit vector"]
    Normalize --> Vector["Output Vector<br/>(d dimensions)"]
    Vector --> Store["Store in<br/>Vector Index"]
```

---

## Retrieval Methods

### Semantic Search (Vector Similarity)

```mermaid
flowchart TD
    QueryVec["Query Embedding<br/>(1536-d)"] --> ANN["ANN Index<br/>(FAISS / HNSW)"]
    ANN --> Candidates["Top-K candidates<br/>(k=20)"]
    Candidates --> Filter["Metadata Filter<br/>(date, source, type)"]
    Filter --> Score["Cosine similarity<br/>scores"]
    Score --> Results["Ranked results"]
```

### Keyword Search (BM25)

```mermaid
flowchart TD
    Query["Query Text"] --> Tokenize["Tokenize + Stem"]
    Tokenize --> IDF["Lookup IDF<br/>values"]
    IDF --> TFIDF["Compute TF-IDF<br/>for each doc"]
    TFIDF --> BM25["BM25 Score<br/>= Σ IDF × TF × (k1+1) / (TF + k1×(1-b+b×dl/avgdl))"]
    BM25 --> Results["Ranked results"]
```

### Hybrid Retrieval

```mermaid
flowchart TD
    Query["User Query"] --> Semantic["Semantic Search<br/>(weight: 0.7)"]
    Query --> Keyword["Keyword Search<br/>(weight: 0.3)"]
    Semantic --> Scores1["Semantic scores<br/>(0.0 - 1.0)"]
    Keyword --> Scores2["Keyword scores<br/>(0.0 - 1.0)"]
    Scores1 --> Fusion["Score Fusion<br/>combined = w_s × sem + w_k × kw"]
    Scores2 --> Fusion
    Fusion --> Normalized["Normalized scores"]
    Normalized --> Sorted["Sort descending"]
    Sorted --> Results["Top-K results"]
```

**Fusion strategies**:
- **Linear**: `score = w₁·semantic + w₂·keyword` (simple, fast)
- **Reciprocal Rank Fusion (RRF)**: `score = Σ 1/(k + rank_i)` (rank-based, robust)
- **Convex combination**: `score = α·sem + (1-α)·kw` where α adapts to query type

---

## Reranking

### Cross-Encoder Reranking

```mermaid
flowchart TD
    Query["Query"] --> Pairs["Create (query, doc) pairs<br/>for top-K candidates"]
    Pairs --> CrossEnc["Cross-encoder model<br/>e.g. ms-marco-MiniLM"]
    CrossEnc --> Scores["Per-pair relevance scores"]
    Scores --> Rerank["Sort by score descending"]
    Rerank --> TopN["Return top-N"]
```

**Why rerank?** Cross-encoders see query and document together, capturing fine-grained
relevance that bi-encoder embeddings miss. Typical improvement: 15-30% MRR.

### Score Thresholding

After reranking, apply a minimum score threshold to filter low-quality results:

```mermaid
flowchart LR
    Reranked["Reranked results<br/>(scores 0.0-1.0)"] --> Threshold{"score >= 0.3?"}
    Threshold -->|Yes| Keep["Keep result"]
    Threshold -->|No| Drop["Drop result"]
    Keep --> Output["Final results"]
```

---

## Retrieval Configuration Reference

```yaml
# retrieval_config.yaml
retrieval:
  mode: hybrid                    # semantic | keyword | hybrid
  top_k: 20                       # candidates before reranking
  final_k: 5                      # results after reranking
  similarity_threshold: 0.3       # minimum cosine similarity
  score_threshold: 0.1            # minimum combined score

  semantic:
    weight: 0.7
    use_ann_index: true
    ef_search: 128                # HNSW ef_search

  keyword:
    weight: 0.3
    bm25_k1: 1.5
    bm25_b: 0.75
    min_term_length: 2

  reranking:
    enabled: true
    model: ms-marco-MiniLM-L-6-v2
    top_k: 5
    score_threshold: 0.3

  deduplication:
    enabled: true
    similarity_threshold: 0.85
    strategy: semantic            # semantic | exact | jaccard

  metadata_filter:
    enabled: false
    allowed_sources: []
    date_range: null
```

---

## Metadata Filtering

```mermaid
flowchart TD
    Query["Query + Filters"] --> Parse["Parse filter criteria"]
    Parse --> FilterType{"Filter type"}
    FilterType -->|"Source filter"| SourceF["Include docs<br/>from specific sources"]
    FilterType -->|"Date filter"| DateF["Include docs within<br/>date range"]
    FilterType -->|"Type filter"| TypeF["Include docs of<br/>specific type"]
    FilterType -->|"Custom filter"| CustomF["Apply custom<br/>predicate"]
    SourceF --> Apply["Apply pre-filter<br/>to index"]
    DateF --> Apply
    TypeF --> Apply
    CustomF --> Apply
    Apply --> Search["Run retrieval<br/>on filtered set"]
```

---

## Query Expansion Techniques

### Multi-Query Expansion

```mermaid
flowchart TD
    Query["Original Query"] --> LLM["LLM generates<br/>N paraphrases"]
    LLM --> Q1["Paraphrase 1"]
    LLM --> Q2["Paraphrase 2"]
    LLM --> Q3["Paraphrase 3"]
    Q1 --> Ret1["Retrieve<br/>results 1"]
    Q2 --> Ret2["Retrieve<br/>results 2"]
    Q3 --> Ret3["Retrieve<br/>results 3"]
    Ret1 --> Merge["Merge & deduplicate<br/>all result sets"]
    Ret2 --> Merge
    Ret3 --> Merge
    Merge --> Final["Final ranked results"]
```

### HyDE (Hypothetical Document Embedding)

```mermaid
flowchart LR
    Query["Query"] --> GenDoc["LLM generates<br/>hypothetical answer"]
    GenDoc --> EmbedDoc["Embed the<br/>hypothetical doc"]
    EmbedDoc --> Search["Search with doc<br/>embedding (not query)"]
    Search --> Results["Results ranked by<br/>real doc similarity"]
```

---

## Error Handling

| Error | Fallback |
|-------|----------|
| Embedding timeout | Fall back to keyword search |
| Empty retrieval results | Broaden query, reduce threshold |
| Index unavailable | Serve from cache or skip RAG |
| Token overflow post-retrieval | Truncate lowest-scored chunks |
| Duplicate chunks across sources | Semantic dedup with threshold=0.85 |

---

## Monitoring and Metrics

Track these per-query:
- **Retrieval latency** (p50, p95, p99)
- **Number of candidates** before/after reranking
- **Score distribution** of returned chunks
- **Cache hit rate** (if caching enabled)
- **Chunk utilization** (what % of retrieved chunks actually fit in context)
