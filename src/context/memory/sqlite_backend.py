"""
SQLite Memory Backend for Multi-Agent Engineering System.

Provides a persistent SQLite-based memory store with full CRUD, search,
TTL support, and indexing for efficient retrieval.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import threading
import time
import uuid
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Generator, List, Optional, Sequence, Set, Tuple

from .store import (
    MemoryEntry,
    MemoryPriority,
    MemoryQuery,
    MemoryStore,
    MemoryType,
    SearchResult,
)

logger = logging.getLogger(__name__)


class SQLiteMemoryStore(MemoryStore):
    """
    SQLite-backed persistent memory store.

    Provides full CRUD operations, indexed search, TTL support,
    and thread-safe access for persistent memory storage.
    """

    def __init__(
        self,
        db_path: str = "memory.db",
        max_connections: int = 5,
        enable_wal: bool = True,
    ) -> None:
        self._db_path = db_path
        self._max_connections = max_connections
        self._enable_wal = enable_wal
        self._local = threading.local()
        self._lock = threading.Lock()
        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL" if self._enable_wal else "PRAGMA journal_mode=DELETE")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA cache_size=-64000")
            self._local.conn = conn
        return self._local.conn

    @contextmanager
    def _transaction(self) -> Generator[sqlite3.Connection, None, None]:
        conn = self._get_conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise

    def _init_db(self) -> None:
        with self._lock:
            os.makedirs(os.path.dirname(self._db_path) or ".", exist_ok=True)

        conn = self._get_conn()
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS memory_entries (
                entry_id TEXT PRIMARY KEY,
                content TEXT NOT NULL,
                memory_type TEXT NOT NULL,
                key_name TEXT,
                embedding BLOB,
                metadata TEXT DEFAULT '{}',
                priority INTEGER DEFAULT 2,
                created_at REAL NOT NULL,
                last_accessed REAL NOT NULL,
                access_count INTEGER DEFAULT 0,
                ttl_seconds REAL,
                tags TEXT DEFAULT '[]',
                source TEXT DEFAULT '',
                confidence REAL DEFAULT 1.0,
                decay_rate REAL DEFAULT 0.01,
                compressed INTEGER DEFAULT 0,
                parent_id TEXT DEFAULT '',
                associations TEXT DEFAULT '[]'
            );

            CREATE INDEX IF NOT EXISTS idx_memory_type ON memory_entries(memory_type);
            CREATE INDEX IF NOT EXISTS idx_memory_key ON memory_entries(key_name);
            CREATE INDEX IF NOT EXISTS idx_memory_source ON memory_entries(source);
            CREATE INDEX IF NOT EXISTS idx_memory_created ON memory_entries(created_at);
            CREATE INDEX IF NOT EXISTS idx_memory_accessed ON memory_entries(last_accessed);
            CREATE INDEX IF NOT EXISTS idx_memory_confidence ON memory_entries(confidence);
            CREATE INDEX IF NOT EXISTS idx_memory_priority ON memory_entries(priority);

            CREATE TABLE IF NOT EXISTS memory_tags (
                entry_id TEXT NOT NULL,
                tag TEXT NOT NULL,
                PRIMARY KEY (entry_id, tag),
                FOREIGN KEY (entry_id) REFERENCES memory_entries(entry_id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_tag_name ON memory_tags(tag);

            CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
                entry_id,
                content,
                tags,
                metadata
            );
        """)
        logger.info("SQLite memory store initialized: %s", self._db_path)

    def _row_to_entry(self, row: sqlite3.Row) -> MemoryEntry:
        entry_dict = dict(row)
        tags_raw = entry_dict.get("tags", "[]")
        tags = set(json.loads(tags_raw)) if isinstance(tags_raw, str) else set(tags_raw)
        metadata = json.loads(entry_dict.get("metadata", "{}"))
        associations_raw = entry_dict.get("associations", "[]")
        associations = set(json.loads(associations_raw)) if isinstance(associations_raw, str) else set(associations_raw)

        return MemoryEntry(
            entry_id=entry_dict["entry_id"],
            content=entry_dict["content"],
            memory_type=MemoryType[entry_dict["memory_type"]],
            key=entry_dict.get("key_name") or "",
            embedding=json.loads(entry_dict["embedding"]) if entry_dict.get("embedding") else None,
            metadata=metadata,
            priority=MemoryPriority(entry_dict.get("priority", 2)),
            created_at=entry_dict["created_at"],
            last_accessed=entry_dict["last_accessed"],
            access_count=entry_dict.get("access_count", 0),
            ttl_seconds=entry_dict.get("ttl_seconds"),
            tags=tags,
            source=entry_dict.get("source") or "",
            confidence=entry_dict.get("confidence", 1.0),
            decay_rate=entry_dict.get("decay_rate", 0.01),
            compressed=bool(entry_dict.get("compressed", 0)),
            parent_id=entry_dict.get("parent_id") or "",
            associations=associations,
        )

    def store(self, entry: MemoryEntry) -> str:
        if not entry.entry_id:
            entry.entry_id = str(uuid.uuid4())
        now = time.time()
        if entry.created_at == 0:
            entry.created_at = now
        if entry.last_accessed == 0:
            entry.last_accessed = now

        tags_json = json.dumps(list(entry.tags))
        metadata_json = json.dumps(entry.metadata)
        embedding_json = json.dumps(entry.embedding) if entry.embedding else None
        associations_json = json.dumps(list(entry.associations))

        with self._transaction() as conn:
            conn.execute("""
                INSERT OR REPLACE INTO memory_entries
                (entry_id, content, memory_type, key_name, embedding, metadata,
                 priority, created_at, last_accessed, access_count, ttl_seconds,
                 tags, source, confidence, decay_rate, compressed, parent_id, associations)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                entry.entry_id, entry.content, entry.memory_type.name,
                entry.key, embedding_json, metadata_json,
                entry.priority.value, entry.created_at, entry.last_accessed,
                entry.access_count, entry.ttl_seconds, tags_json,
                entry.source, entry.confidence, entry.decay_rate,
                int(entry.compressed), entry.parent_id, associations_json,
            ))

            for tag in entry.tags:
                conn.execute(
                    "INSERT OR IGNORE INTO memory_tags (entry_id, tag) VALUES (?, ?)",
                    (entry.entry_id, tag),
                )

            try:
                conn.execute("""
                    INSERT INTO memory_fts (entry_id, content, tags, metadata)
                    VALUES (?, ?, ?, ?)
                """, (entry.entry_id, entry.content, tags_json, metadata_json))
            except Exception:
                pass

        return entry.entry_id

    def retrieve(self, entry_id: str) -> MemoryEntry | None:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM memory_entries WHERE entry_id = ?", (entry_id,)
        ).fetchone()
        if not row:
            return None
        entry = self._row_to_entry(row)
        entry.access()
        with self._transaction() as conn:
            conn.execute(
                "UPDATE memory_entries SET last_accessed = ?, access_count = ? WHERE entry_id = ?",
                (entry.last_accessed, entry.access_count, entry_id),
            )
        return entry

    def update(self, entry: MemoryEntry) -> bool:
        existing = self.retrieve(entry.entry_id)
        if not existing:
            return False
        self.store(entry)
        return True

    def delete(self, entry_id: str) -> bool:
        with self._transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM memory_entries WHERE entry_id = ?", (entry_id,)
            )
            conn.execute(
                "DELETE FROM memory_tags WHERE entry_id = ?", (entry_id,)
            )
            try:
                conn.execute(
                    "DELETE FROM memory_fts WHERE entry_id = ?", (entry_id,)
                )
            except Exception:
                pass
            return cursor.rowcount > 0

    def search(self, query: MemoryQuery) -> List[SearchResult]:
        conditions: List[str] = []
        params: List[Any] = []

        if query.memory_type:
            conditions.append("memory_type = ?")
            params.append(query.memory_type.name)

        if query.source:
            conditions.append("source = ?")
            params.append(query.source)

        if query.min_confidence > 0:
            conditions.append("confidence >= ?")
            params.append(query.min_confidence)

        if query.max_age_seconds:
            cutoff = time.time() - query.max_age_seconds
            conditions.append("created_at >= ?")
            params.append(cutoff)

        if not query.include_expired:
            now = time.time()
            conditions.append("(ttl_seconds IS NULL OR created_at + ttl_seconds > ?)")
            params.append(now)

        for key, value in query.metadata_filters.items():
            conditions.append(f"json_extract(metadata, '$.{key}') = ?")
            params.append(value if not isinstance(value, (dict, list)) else json.dumps(value))

        where_clause = " AND ".join(conditions) if conditions else "1=1"

        order_clause = "ORDER BY "
        if query.sort_by == "priority":
            order_clause += "priority DESC, last_accessed DESC"
        elif query.sort_by == "recency":
            order_clause += "created_at DESC"
        elif query.sort_by == "access":
            order_clause += "access_count DESC"
        else:
            order_clause += "confidence DESC, last_accessed DESC"

        if query.tags:
            tag_conditions = []
            for tag in query.tags:
                tag_conditions.append("entry_id IN (SELECT entry_id FROM memory_tags WHERE tag = ?)")
                params.append(tag)
            tag_where = " OR ".join(tag_conditions)
            where_clause = f"({where_clause}) AND ({tag_where})"

        conn = self._get_conn()
        sql = f"SELECT * FROM memory_entries WHERE {where_clause} {order_clause} LIMIT ?"
        params.append(query.limit)

        rows = conn.execute(sql, params).fetchall()
        results: List[SearchResult] = []

        for row in rows:
            entry = self._row_to_entry(row)
            score = self._compute_score(entry, query)
            results.append(SearchResult(
                entry=entry,
                score=score,
                match_type="sqlite_search",
            ))

        if query.text:
            try:
                fts_results = self._fts_search(query)
                seen_ids = {r.entry.entry_id for r in results}
                for fts_r in fts_results:
                    if fts_r.entry.entry_id not in seen_ids:
                        results.append(fts_r)
            except Exception:
                pass

        results.sort(key=lambda r: r.score, reverse=True)
        return results[:query.limit]

    def _fts_search(self, query: MemoryQuery) -> List[SearchResult]:
        conn = self._get_conn()
        fts_sql = """
            SELECT entry_id, rank FROM memory_fts
            WHERE memory_fts MATCH ?
            ORDER BY rank
            LIMIT ?
        """
        rows = conn.execute(fts_sql, (query.text, query.limit)).fetchall()
        results: List[SearchResult] = []
        for row in rows:
            entry = self.retrieve(row["entry_id"])
            if entry:
                score = abs(row["rank"])
                results.append(SearchResult(
                    entry=entry,
                    score=score,
                    match_type="fts",
                ))
        return results

    def _compute_score(self, entry: MemoryEntry, query: MemoryQuery) -> float:
        score = entry.effective_priority()
        if query.text:
            query_words = set(query.text.lower().split())
            entry_words = set(entry.content.lower().split())
            if query_words and entry_words:
                overlap = len(query_words & entry_words) / len(query_words)
                score += overlap * 2.0
        if query.memory_type and entry.memory_type == query.memory_type:
            score += 0.5
        if query.tags & entry.tags:
            score += 0.3
        return score

    def list_all(
        self,
        memory_type: MemoryType | None = None,
        limit: int = 100,
    ) -> List[MemoryEntry]:
        conn = self._get_conn()
        if memory_type:
            rows = conn.execute(
                "SELECT * FROM memory_entries WHERE memory_type = ? ORDER BY last_accessed DESC LIMIT ?",
                (memory_type.name, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM memory_entries ORDER BY last_accessed DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_entry(row) for row in rows]

    def count(self, memory_type: MemoryType | None = None) -> int:
        conn = self._get_conn()
        if memory_type:
            row = conn.execute(
                "SELECT COUNT(*) as cnt FROM memory_entries WHERE memory_type = ?",
                (memory_type.name,),
            ).fetchone()
        else:
            row = conn.execute("SELECT COUNT(*) as cnt FROM memory_entries").fetchone()
        return row["cnt"] if row else 0

    def clear(self, memory_type: MemoryType | None = None) -> int:
        with self._transaction() as conn:
            if memory_type:
                cursor = conn.execute(
                    "DELETE FROM memory_entries WHERE memory_type = ?",
                    (memory_type.name,),
                )
                conn.execute(
                    "DELETE FROM memory_tags WHERE entry_id NOT IN (SELECT entry_id FROM memory_entries)"
                )
            else:
                cursor = conn.execute("DELETE FROM memory_entries")
                conn.execute("DELETE FROM memory_tags")
                try:
                    conn.execute("DELETE FROM memory_fts")
                except Exception:
                    pass
            return cursor.rowcount

    def get_stats(self) -> Dict[str, Any]:
        conn = self._get_conn()
        total = self.count()
        type_rows = conn.execute(
            "SELECT memory_type, COUNT(*) as cnt FROM memory_entries GROUP BY memory_type"
        ).fetchall()
        type_dist = {row["memory_type"]: row["cnt"] for row in type_rows}

        expired = conn.execute(
            "SELECT COUNT(*) as cnt FROM memory_entries WHERE ttl_seconds IS NOT NULL AND created_at + ttl_seconds < ?",
            (time.time(),),
        ).fetchone()["cnt"]

        avg_confidence = conn.execute(
            "SELECT AVG(confidence) as avg_conf FROM memory_entries"
        ).fetchone()["avg_conf"] or 0.0

        return {
            "total_entries": total,
            "expired_entries": expired,
            "type_distribution": type_dist,
            "avg_confidence": round(avg_confidence, 3),
            "db_path": self._db_path,
        }

    def retrieve_by_key(self, key: str) -> MemoryEntry | None:
        conn = self._get_conn()
        row = conn.execute(
            "SELECT * FROM memory_entries WHERE key_name = ?", (key,)
        ).fetchone()
        if row:
            return self._row_to_entry(row)
        return None

    def delete_expired(self) -> int:
        now = time.time()
        with self._transaction() as conn:
            cursor = conn.execute(
                "DELETE FROM memory_entries WHERE ttl_seconds IS NOT NULL AND created_at + ttl_seconds < ?",
                (now,),
            )
            return cursor.rowcount

    def get_entries_by_tag(self, tag: str, limit: int = 100) -> List[MemoryEntry]:
        conn = self._get_conn()
        rows = conn.execute(
            """SELECT me.* FROM memory_entries me
               INNER JOIN memory_tags mt ON me.entry_id = mt.entry_id
               WHERE mt.tag = ?
               ORDER BY me.last_accessed DESC LIMIT ?""",
            (tag, limit),
        ).fetchall()
        return [self._row_to_entry(row) for row in rows]

    def update_confidence(self, entry_id: str, confidence: float) -> bool:
        with self._transaction() as conn:
            cursor = conn.execute(
                "UPDATE memory_entries SET confidence = ? WHERE entry_id = ?",
                (confidence, entry_id),
            )
            return cursor.rowcount > 0

    def close(self) -> None:
        if hasattr(self._local, "conn") and self._local.conn:
            self._local.conn.close()
            self._local.conn = None
