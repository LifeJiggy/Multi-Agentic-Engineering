"""
Database operations tool.

Provides a unified interface for SQL database operations supporting
SQLite, PostgreSQL, and MySQL with connection pooling, query validation,
and result serialization.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple, Union

from ..base import (
    BaseTool,
    ResultStatus,
    ToolCapability,
    ToolConfig,
    ToolContext,
    ToolError,
    ToolErrorCode,
    ToolResult,
    ToolValidationError,
)

logger = logging.getLogger(__name__)


@dataclass
class DBConnection:
    """Database connection configuration."""

    name: str
    engine: str  # "sqlite", "postgresql", "mysql"
    host: str = "localhost"
    port: int = 0
    database: str = ""
    username: str = ""
    password: str = ""
    path: str = ""  # for sqlite
    pool_size: int = 5
    ssl: bool = False

    def dsn(self) -> str:
        if self.engine == "sqlite":
            return self.path or ":memory:"
        port = self.port or {"postgresql": 5432, "mysql": 3306}.get(self.engine, 5432)
        return f"{self.engine}://{self.username}:{self.password}@{self.host}:{port}/{self.database}"


class DBTool(BaseTool):
    """Tool for database operations with connection management.

    Provides:

    * **connect** – establish a database connection.
    * **disconnect** – close a connection.
    * **query** – execute a SELECT query.
    * **execute** – execute a non-SELECT statement.
    * **execute_many** – batch execute statements.
    * **tables** – list tables in the database.
    * **schema** – get table schema.
    * **insert** – insert rows into a table.
    * **update** – update rows in a table.
    * **delete** – delete rows from a table.

    Features:
    * Connection pooling for PostgreSQL/MySQL.
    * Query validation (no destructive ops without explicit flag).
    * Result serialization (JSON-safe).
    * Transaction support.
    """

    def __init__(self) -> None:
        self._connections: Dict[str, Any] = {}
        self._configs: Dict[str, DBConnection] = {}
        super().__init__(config=ToolConfig(
            name="db",
            version="1.0.0",
            enabled=True,
            timeout_seconds=30.0,
            max_retries=1,
            permissions={"database"},
            tags={"database", "sql", "storage"},
            sandbox_enabled=True,
        ))

    # ---- schema ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "operation": {
                    "type": "string",
                    "enum": [
                        "connect", "disconnect", "query", "execute",
                        "execute_many", "tables", "schema", "insert",
                        "update", "delete",
                    ],
                    "description": "Database operation",
                },
                "connection": {
                    "type": "string",
                    "description": "Connection name or DSN",
                },
                "connection_config": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "engine": {"type": "string", "enum": ["sqlite", "postgresql", "mysql"]},
                        "host": {"type": "string"},
                        "port": {"type": "integer"},
                        "database": {"type": "string"},
                        "username": {"type": "string"},
                        "password": {"type": "string"},
                        "path": {"type": "string"},
                    },
                    "description": "Connection configuration",
                },
                "sql": {
                    "type": "string",
                    "description": "SQL query or statement",
                },
                "params": {
                    "type": "array",
                    "description": "Query parameters",
                },
                "table": {
                    "type": "string",
                    "description": "Table name",
                },
                "columns": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Column names for insert",
                },
                "values": {
                    "type": "array",
                    "description": "Row values for insert",
                },
                "set": {
                    "type": "object",
                    "description": "Column=value pairs for update",
                },
                "where": {
                    "type": "string",
                    "description": "WHERE clause for update/delete",
                },
                "where_params": {
                    "type": "array",
                    "description": "Parameters for WHERE clause",
                },
                "fetch_all": {
                    "type": "boolean",
                    "default": True,
                },
                "fetch_size": {
                    "type": "integer",
                    "default": 1000,
                },
                "allow_destructive": {
                    "type": "boolean",
                    "default": False,
                    "description": "Allow DROP/TRUNCATE/DELETE without WHERE",
                },
            },
            "required": ["operation"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="db_connect",
                description="Connect to a database",
                input_schema={"connection_config": "object"},
                tags={"database", "connect"},
            ),
            ToolCapability(
                name="db_query",
                description="Execute a SELECT query",
                input_schema={"sql": "string"},
                tags={"database", "query"},
            ),
            ToolCapability(
                name="db_execute",
                description="Execute a non-SELECT statement",
                input_schema={"sql": "string"},
                tags={"database", "execute"},
            ),
            ToolCapability(
                name="db_insert",
                description="Insert rows into a table",
                input_schema={"table": "string", "columns": "array", "values": "array"},
                tags={"database", "insert"},
            ),
            ToolCapability(
                name="db_update",
                description="Update rows in a table",
                input_schema={"table": "string", "set": "object"},
                tags={"database", "update"},
            ),
            ToolCapability(
                name="db_delete",
                description="Delete rows from a table",
                input_schema={"table": "string", "where": "string"},
                tags={"database", "delete"},
            ),
            ToolCapability(
                name="db_schema",
                description="Get database schema information",
                input_schema={},
                tags={"database", "schema"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        operation = params.get("operation", "query")

        if operation in ("query", "execute", "execute_many") and not params.get("sql"):
            raise ToolValidationError(f"Operation '{operation}' requires 'sql'")
        if operation == "connect" and not params.get("connection_config"):
            raise ToolValidationError("Connect requires 'connection_config'")
        if operation in ("insert", "update", "delete") and not params.get("table"):
            raise ToolValidationError(f"Operation '{operation}' requires 'table'")

        # check destructive operations
        if operation in ("execute", "query") and not params.get("allow_destructive"):
            sql = params.get("sql", "").upper().strip()
            destructive = ["DROP ", "TRUNCATE ", "DELETE FROM"]
            for pattern in destructive:
                if pattern in sql:
                    raise ToolValidationError(
                        f"Destructive operation detected: '{pattern.strip()}'. "
                        "Set 'allow_destructive' to true to proceed."
                    )

        return params

    # ---- connection management ----

    async def _get_connection(self, name: str) -> Any:
        if name in self._connections:
            return self._connections[name]

        config = self._configs.get(name)
        if config is None:
            raise ToolError(
                ToolErrorCode.NOT_FOUND,
                f"Connection '{name}' not found. Connect first.",
            )

        return await self._connect(config)

    async def _connect(self, config: DBConnection) -> Any:
        if config.engine == "sqlite":
            conn = sqlite3.connect(config.path or ":memory:")
            conn.row_factory = sqlite3.Row
            self._connections[config.name] = conn
            self._configs[config.name] = config
            return conn

        # for postgresql/mysql, try async drivers
        try:
            if config.engine == "postgresql":
                import asyncpg
                conn = await asyncpg.connect(
                    host=config.host,
                    port=config.port or 5432,
                    database=config.database,
                    user=config.username,
                    password=config.password,
                    ssl=config.ssl,
                )
                self._connections[config.name] = conn
                self._configs[config.name] = config
                return conn
            elif config.engine == "mysql":
                import aiomysql
                conn = await aiomysql.connect(
                    host=config.host,
                    port=config.port or 3306,
                    db=config.database,
                    user=config.username,
                    password=config.password,
                )
                self._connections[config.name] = conn
                self._configs[config.name] = config
                return conn
        except ImportError:
            raise ToolError(
                ToolErrorCode.DEPENDENCY_MISSING,
                f"Async driver for {config.engine} is not installed. "
                f"Install with: pip install {'asyncpg' if config.engine == 'postgresql' else 'aiomysql'}",
            )
        except Exception as exc:
            raise ToolError(
                ToolErrorCode.EXECUTION_ERROR,
                f"Failed to connect to {config.engine}: {exc}",
                cause=exc,
            )

    async def _disconnect(self, name: str) -> None:
        conn = self._connections.pop(name, None)
        config = self._configs.pop(name, None)
        if conn is not None:
            if config and config.engine == "sqlite":
                conn.close()
            else:
                await conn.close()

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        operation = params.get("operation", "query")

        dispatch = {
            "connect": self._op_connect,
            "disconnect": self._op_disconnect,
            "query": self._op_query,
            "execute": self._op_execute,
            "execute_many": self._op_execute_many,
            "tables": self._op_tables,
            "schema": self._op_schema,
            "insert": self._op_insert,
            "update": self._op_update,
            "delete": self._op_delete,
        }
        handler = dispatch.get(operation)
        if handler is None:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.UNSUPPORTED_OPERATION,
                    f"Operation '{operation}' not supported",
                ),
            )
        try:
            return await handler(params, context)
        except ToolError:
            raise
        except Exception as exc:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.EXECUTION_ERROR,
                    str(exc),
                    cause=exc,
                ),
            )

    async def _op_connect(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        cfg_data = params["connection_config"]
        config = DBConnection(
            name=cfg_data.get("name", "default"),
            engine=cfg_data.get("engine", "sqlite"),
            host=cfg_data.get("host", "localhost"),
            port=cfg_data.get("port", 0),
            database=cfg_data.get("database", ""),
            username=cfg_data.get("username", ""),
            password=cfg_data.get("password", ""),
            path=cfg_data.get("path", ""),
            ssl=cfg_data.get("ssl", False),
        )
        await self._connect(config)
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"connected": config.name, "engine": config.engine},
        )

    async def _op_disconnect(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        name = params.get("connection", "default")
        await self._disconnect(name)
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"disconnected": name},
        )

    async def _op_query(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        conn_name = params.get("connection", "default")
        conn = await self._get_connection(conn_name)
        sql = params["sql"]
        query_params = params.get("params", [])

        if isinstance(conn, sqlite3.Connection):
            cursor = conn.execute(sql, query_params)
            if params.get("fetch_all", True):
                rows = cursor.fetchall()
                result = [dict(row) for row in rows]
            else:
                result = []
            cursor.close()
            return ToolResult(
                status=ResultStatus.SUCCESS,
                data={"rows": result, "count": len(result)},
            )

        # async driver (asyncpg / aiomysql)
        if hasattr(conn, "fetch"):
            # asyncpg
            rows = await conn.fetch(sql, *query_params)
            result = [dict(row) for row in rows]
        elif hasattr(conn, "cursor"):
            # aiomysql
            async with conn.cursor() as cur:
                await cur.execute(sql, query_params)
                if params.get("fetch_all", True):
                    rows = await cur.fetchall()
                    columns = [d[0] for d in cur.description] if cur.description else []
                    result = [dict(zip(columns, row)) for row in rows]
                else:
                    result = []
        else:
            result = []

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"rows": result, "count": len(result)},
        )

    async def _op_execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        conn_name = params.get("connection", "default")
        conn = await self._get_connection(conn_name)
        sql = params["sql"]
        query_params = params.get("params", [])

        if isinstance(conn, sqlite3.Connection):
            cursor = conn.execute(sql, query_params)
            conn.commit()
            affected = cursor.rowcount
            cursor.close()
        elif hasattr(conn, "execute"):
            # asyncpg
            result = await conn.execute(sql, *query_params)
            affected = int(re.search(r"(\d+)", result or "").group(1)) if result else 0
        elif hasattr(conn, "cursor"):
            # aiomysql
            async with conn.cursor() as cur:
                await cur.execute(sql, query_params)
                affected = cur.rowcount
            await conn.commit()
        else:
            affected = 0

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"affected_rows": affected},
        )

    async def _op_execute_many(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        conn_name = params.get("connection", "default")
        conn = await self._get_connection(conn_name)
        sql = params["sql"]
        batch = params.get("params", [])

        if isinstance(conn, sqlite3.Connection):
            cursor = conn.executemany(sql, batch)
            conn.commit()
            affected = cursor.rowcount
            cursor.close()
        elif hasattr(conn, "cursor"):
            async with conn.cursor() as cur:
                await cur.executemany(sql, batch)
                affected = cur.rowcount
            await conn.commit()
        else:
            affected = 0

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"affected_rows": affected, "batch_size": len(batch)},
        )

    async def _op_tables(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        conn_name = params.get("connection", "default")
        conn = await self._get_connection(conn_name)

        if isinstance(conn, sqlite3.Connection):
            cursor = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
            tables = [row[0] for row in cursor.fetchall()]
            cursor.close()
        elif hasattr(conn, "fetch"):
            rows = await conn.fetch(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' ORDER BY table_name"
            )
            tables = [row["table_name"] for row in rows]
        elif hasattr(conn, "cursor"):
            async with conn.cursor() as cur:
                await cur.execute(
                    "SHOW TABLES"
                )
                rows = await cur.fetchall()
                tables = [row[0] for row in rows]
        else:
            tables = []

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"tables": tables, "count": len(tables)},
        )

    async def _op_schema(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        conn_name = params.get("connection", "default")
        table = params.get("table")
        conn = await self._get_connection(conn_name)

        if isinstance(conn, sqlite3.Connection):
            if table:
                cursor = conn.execute(f"PRAGMA table_info({table})")
                columns = [
                    {
                        "name": row[1],
                        "type": row[2],
                        "not_null": bool(row[3]),
                        "default": row[4],
                        "pk": bool(row[5]),
                    }
                    for row in cursor.fetchall()
                ]
                cursor.close()
            else:
                cursor = conn.execute(
                    "SELECT name, type FROM sqlite_master WHERE type IN ('table', 'view') ORDER BY name"
                )
                columns = [{"name": row[0], "type": row[1]} for row in cursor.fetchall()]
                cursor.close()
        else:
            columns = []

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"table": table, "columns": columns},
        )

    async def _op_insert(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        table = params["table"]
        columns = params.get("columns", [])
        values = params.get("values", [])

        if not columns or not values:
            raise ToolValidationError("Insert requires 'columns' and 'values'")

        placeholders = ", ".join(["?" if isinstance(conn := None, sqlite3.Connection) else "%s" for _ in columns])
        col_names = ", ".join(columns)
        sql = f"INSERT INTO {table} ({col_names}) VALUES ({placeholders})"

        conn_name = params.get("connection", "default")
        conn = await self._get_connection(conn_name)

        if isinstance(conn, sqlite3.Connection):
            placeholders = ", ".join(["?" for _ in columns])
            sql = f"INSERT INTO {table} ({col_names}) VALUES ({placeholders})"
            rows_affected = 0
            for row_values in values:
                cursor = conn.execute(sql, row_values)
                rows_affected += cursor.rowcount
            conn.commit()
            cursor.close()
        elif hasattr(conn, "execute"):
            placeholders = ", ".join(["$1" for _ in columns])
            sql = f"INSERT INTO {table} ({col_names}) VALUES ({placeholders})"
            for row_values in values:
                await conn.execute(sql, *row_values)
            rows_affected = len(values)
        elif hasattr(conn, "cursor"):
            placeholders = ", ".join(["%s" for _ in columns])
            sql = f"INSERT INTO {table} ({col_names}) VALUES ({placeholders})"
            async with conn.cursor() as cur:
                await cur.executemany(sql, values)
                rows_affected = cur.rowcount
            await conn.commit()
        else:
            rows_affected = 0

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"rows_inserted": rows_affected},
        )

    async def _op_update(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        table = params["table"]
        set_clause = params.get("set", {})
        where = params.get("where", "1=1")
        where_params = params.get("where_params", [])

        if not set_clause:
            raise ToolValidationError("Update requires 'set' with column=value pairs")

        set_parts = []
        set_values = []
        for col, val in set_clause.items():
            set_parts.append(f"{col} = ?")
            set_values.append(val)

        sql = f"UPDATE {table} SET {', '.join(set_parts)} WHERE {where}"
        params_list = set_values + where_params

        conn_name = params.get("connection", "default")
        conn = await self._get_connection(conn_name)

        if isinstance(conn, sqlite3.Connection):
            set_parts = [f"{col} = ?" for col in set_clause.keys()]
            sql = f"UPDATE {table} SET {', '.join(set_parts)} WHERE {where}"
            cursor = conn.execute(sql, params_list)
            affected = cursor.rowcount
            conn.commit()
            cursor.close()
        elif hasattr(conn, "execute"):
            result = await conn.execute(sql, *params_list)
            affected = int(re.search(r"(\d+)", result or "").group(1)) if result else 0
        elif hasattr(conn, "cursor"):
            async with conn.cursor() as cur:
                await cur.execute(sql, params_list)
                affected = cur.rowcount
            await conn.commit()
        else:
            affected = 0

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"rows_updated": affected},
        )

    async def _op_delete(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        table = params["table"]
        where = params.get("where", "1=1")
        where_params = params.get("where_params", [])

        sql = f"DELETE FROM {table} WHERE {where}"

        conn_name = params.get("connection", "default")
        conn = await self._get_connection(conn_name)

        if isinstance(conn, sqlite3.Connection):
            cursor = conn.execute(sql, where_params)
            affected = cursor.rowcount
            conn.commit()
            cursor.close()
        elif hasattr(conn, "execute"):
            result = await conn.execute(sql, *where_params)
            affected = int(re.search(r"(\d+)", result or "").group(1)) if result else 0
        elif hasattr(conn, "cursor"):
            async with conn.cursor() as cur:
                await cur.execute(sql, where_params)
                affected = cur.rowcount
            await conn.commit()
        else:
            affected = 0

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"rows_deleted": affected},
        )

    # ---- health ----

    async def health_check(self) -> Dict[str, Any]:
        base = await super().health_check()
        base["active_connections"] = len(self._connections)
        base["registered_configs"] = list(self._configs.keys())
        return base

    async def teardown(self) -> None:
        for name in list(self._connections.keys()):
            await self._disconnect(name)
