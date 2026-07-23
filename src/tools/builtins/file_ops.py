"""
File operations tool.

Provides read, write, list, search, copy, move, and delete operations
on the local filesystem with sandbox-aware path validation, atomic
writes, and proper error handling.
"""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import logging
import os
import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional, Set

from ..base import (
    BaseTool,
    ResultStatus,
    ToolCapability,
    ToolConfig,
    ToolContext,
    ToolError,
    ToolErrorCode,
    ToolResult,
    ToolSandboxViolation,
    ToolValidationError,
)

logger = logging.getLogger(__name__)


class FileOpsTool(BaseTool):
    """Tool for filesystem operations with sandbox enforcement.

    Provides:

    * **read** – read file contents with encoding detection.
    * **write** – write/overwrite files atomically.
    * **list** – list directory contents with filtering.
    * **search** – glob-based file search.
    * **grep** – content search within files.
    * **copy** – copy files/directories.
    * **move** – move/rename files.
    * **delete** – delete files/directories.
    * **mkdir** – create directories recursively.
    * **stat** – file metadata.
    """

    _config_instance: Optional[ToolConfig] = None

    def __init__(
        self,
        *,
        allowed_roots: Optional[List[str]] = None,
        max_file_size: int = 10 * 1024 * 1024,
        denied_patterns: Optional[List[str]] = None,
    ) -> None:
        self._allowed_roots = allowed_roots or ["."]
        self._max_file_size = max_file_size
        self._denied_patterns = denied_patterns or [
            "*.env", "*.key", "*.pem", "*.secret"
        ]
        super().__init__(config=ToolConfig(
            name="file_ops",
            version="1.0.0",
            enabled=True,
            timeout_seconds=30.0,
            max_retries=0,
            permissions={"file_read", "file_write"},
            tags={"file", "filesystem"},
            sandbox_enabled=True,
        ))

    # ---- path security ----

    def _resolve_and_check(
        self, path: str, context: ToolContext
    ) -> Path:
        """Resolve path and enforce sandbox."""
        base = Path(context.workspace) if context.workspace else Path(".")
        target = (base / path).resolve()

        # check against denied patterns
        name = target.name
        for pattern in self._denied_patterns:
            if fnmatch.fnmatch(name, pattern):
                raise ToolSandboxViolation(
                    f"Access denied: '{name}' matches denied pattern '{pattern}'",
                    violation_type="denied_pattern",
                )

        # check against allowed roots
        allowed = False
        roots = [Path(r).resolve() for r in self._allowed_roots]
        if not roots:
            roots = [Path(".").resolve()]
        for root in roots:
            try:
                target.relative_to(root)
                allowed = True
                break
            except ValueError:
                continue

        if not allowed:
            raise ToolSandboxViolation(
                f"Path '{path}' is outside allowed directories",
                violation_type="path_violation",
            )
        return target

    def _is_denied(self, filename: str) -> bool:
        for pattern in self._denied_patterns:
            if fnmatch.fnmatch(filename, pattern):
                return True
        return False

    # ---- schema ----

    def get_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "operation": {
                    "type": "string",
                    "enum": [
                        "read", "write", "list", "search", "grep",
                        "copy", "move", "delete", "mkdir", "stat",
                    ],
                    "description": "File operation to perform",
                },
                "path": {
                    "type": "string",
                    "description": "Target file/directory path",
                },
                "content": {
                    "type": "string",
                    "description": "Content to write (for write operation)",
                },
                "destination": {
                    "type": "string",
                    "description": "Destination path (for copy/move)",
                },
                "pattern": {
                    "type": "string",
                    "description": "Glob pattern (for search operation)",
                },
                "query": {
                    "type": "string",
                    "description": "Search string (for grep operation)",
                },
                "encoding": {
                    "type": "string",
                    "default": "utf-8",
                    "description": "File encoding",
                },
                "recursive": {
                    "type": "boolean",
                    "default": False,
                    "description": "Recursive directory operations",
                },
                "max_results": {
                    "type": "integer",
                    "default": 100,
                },
                "include_pattern": {
                    "type": "string",
                    "description": "Include files matching this glob",
                },
                "exclude_pattern": {
                    "type": "string",
                    "description": "Exclude files matching this glob",
                },
                "line_numbers": {
                    "type": "boolean",
                    "default": False,
                    "description": "Include line numbers in grep output",
                },
                "context_lines": {
                    "type": "integer",
                    "default": 0,
                    "description": "Context lines around grep matches",
                },
            },
            "required": ["operation"],
        }

    def get_capabilities(self) -> List[ToolCapability]:
        return [
            ToolCapability(
                name="file_read",
                description="Read file contents",
                input_schema={"path": "string"},
                tags={"file", "read"},
            ),
            ToolCapability(
                name="file_write",
                description="Write content to a file",
                input_schema={"path": "string", "content": "string"},
                tags={"file", "write"},
            ),
            ToolCapability(
                name="file_list",
                description="List directory contents",
                input_schema={"path": "string"},
                tags={"file", "list"},
            ),
            ToolCapability(
                name="file_search",
                description="Search for files by glob pattern",
                input_schema={"pattern": "string"},
                tags={"file", "search"},
            ),
            ToolCapability(
                name="file_grep",
                description="Search file contents by regex",
                input_schema={"query": "string"},
                tags={"file", "grep"},
            ),
            ToolCapability(
                name="file_copy",
                description="Copy files or directories",
                input_schema={"path": "string", "destination": "string"},
                tags={"file", "copy"},
            ),
            ToolCapability(
                name="file_move",
                description="Move or rename files",
                input_schema={"path": "string", "destination": "string"},
                tags={"file", "move"},
            ),
            ToolCapability(
                name="file_delete",
                description="Delete files or directories",
                input_schema={"path": "string"},
                tags={"file", "delete"},
            ),
        ]

    # ---- validation ----

    async def validate_input(self, params: Dict[str, Any]) -> Dict[str, Any]:
        params = await super().validate_input(params)
        operation = params.get("operation", "read")
        needs_path = operation in (
            "read", "write", "list", "search", "copy", "move",
            "delete", "mkdir", "stat",
        )
        if needs_path and not params.get("path"):
            raise ToolValidationError(
                f"Operation '{operation}' requires a 'path'"
            )
        if operation == "write" and params.get("content") is None:
            raise ToolValidationError("Write operation requires 'content'")
        if operation in ("copy", "move") and not params.get("destination"):
            raise ToolValidationError(
                f"Operation '{operation}' requires a 'destination'"
            )
        if operation == "grep" and not params.get("query"):
            raise ToolValidationError("Grep operation requires a 'query'")
        return params

    # ---- execution ----

    async def _execute(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        operation = params["operation"]
        dispatch = {
            "read": self._op_read,
            "write": self._op_write,
            "list": self._op_list,
            "search": self._op_search,
            "grep": self._op_grep,
            "copy": self._op_copy,
            "move": self._op_move,
            "delete": self._op_delete,
            "mkdir": self._op_mkdir,
            "stat": self._op_stat,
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
        except OSError as exc:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.EXECUTION_ERROR,
                    f"Filesystem error: {exc}",
                    cause=exc,
                ),
            )

    async def _op_read(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        target = self._resolve_and_check(params["path"], context)
        if not target.exists():
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NOT_FOUND,
                    f"File not found: {params['path']}",
                ),
            )
        if not target.is_file():
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.VALIDATION_ERROR,
                    f"Not a file: {params['path']}",
                ),
            )
        if target.stat().st_size > self._max_file_size:
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.RESOURCE_EXHAUSTED,
                    f"File too large ({target.stat().st_size} bytes)",
                ),
            )

        encoding = params.get("encoding", "utf-8")
        try:
            content = target.read_text(encoding=encoding)
        except UnicodeDecodeError:
            # try binary read
            content = target.read_bytes()
            return ToolResult(
                status=ResultStatus.SUCCESS,
                data={"content": content.hex(), "binary": True},
                metadata={"path": str(target), "size": target.stat().st_size},
            )

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"content": content},
            metadata={
                "path": str(target),
                "size": target.stat().st_size,
                "encoding": encoding,
            },
        )

    async def _op_write(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        target = self._resolve_and_check(params["path"], context)
        target.parent.mkdir(parents=True, exist_ok=True)
        encoding = params.get("encoding", "utf-8")
        content = params["content"]

        # atomic write via temp file
        fd, tmp_path = tempfile.mkstemp(
            dir=target.parent, suffix=".tmp", prefix=target.name
        )
        try:
            with os.fdopen(fd, "w", encoding=encoding) as f:
                f.write(content)
            shutil.move(tmp_path, str(target))
        except Exception:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"path": str(target), "bytes_written": len(content.encode(encoding))},
            metadata={"operation": "write"},
        )

    async def _op_list(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        target = self._resolve_and_check(params["path"], context)
        if not target.exists():
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NOT_FOUND,
                    f"Directory not found: {params['path']}",
                ),
            )
        if not target.is_dir():
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.VALIDATION_ERROR,
                    f"Not a directory: {params['path']}",
                ),
            )

        recursive = params.get("recursive", False)
        include = params.get("include_pattern")
        exclude = params.get("exclude_pattern")
        max_results = params.get("max_results", 100)

        entries: List[Dict[str, Any]] = []
        pattern = include or "*"

        if recursive:
            for root, dirs, files in os.walk(str(target)):
                for name in files + dirs:
                    if len(entries) >= max_results:
                        break
                    if not fnmatch.fnmatch(name, pattern):
                        continue
                    if exclude and fnmatch.fnmatch(name, exclude):
                        continue
                    full = os.path.join(root, name)
                    rel = os.path.relpath(full, str(target))
                    st = os.stat(full)
                    entries.append({
                        "name": rel,
                        "type": "dir" if os.path.isdir(full) else "file",
                        "size": st.st_size,
                        "modified": st.st_mtime,
                    })
        else:
            for entry in sorted(target.iterdir()):
                if len(entries) >= max_results:
                    break
                if not fnmatch.fnmatch(entry.name, pattern):
                    continue
                if exclude and fnmatch.fnmatch(entry.name, exclude):
                    continue
                st = entry.stat()
                entries.append({
                    "name": entry.name,
                    "type": "dir" if entry.is_dir() else "file",
                    "size": st.st_size,
                    "modified": st.st_mtime,
                })

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"entries": entries, "count": len(entries)},
            metadata={"path": str(target)},
        )

    async def _op_search(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        base = self._resolve_and_check(params.get("path", "."), context)
        pattern = params.get("pattern", "**/*")
        max_results = params.get("max_results", 100)

        matches: List[str] = []
        for match in base.glob(pattern):
            if len(matches) >= max_results:
                break
            if match.is_file():
                matches.append(str(match.relative_to(base)))

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"matches": matches, "count": len(matches)},
        )

    async def _op_grep(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        import re

        query = params["query"]
        base = self._resolve_and_check(params.get("path", "."), context)
        recursive = params.get("recursive", True)
        max_results = params.get("max_results", 100)
        include = params.get("include_pattern")
        line_numbers = params.get("line_numbers", False)
        context_lines = params.get("context_lines", 0)

        try:
            regex = re.compile(query, re.IGNORECASE)
        except re.error as exc:
            raise ToolValidationError(f"Invalid regex: {exc}")

        results: List[Dict[str, Any]] = []
        search_files: List[Path] = []

        if base.is_file():
            search_files = [base]
        elif recursive:
            for root, dirs, files in os.walk(str(base)):
                for name in files:
                    if include and not fnmatch.fnmatch(name, include):
                        continue
                    search_files.append(Path(root) / name)
        else:
            search_files = [
                f for f in base.iterdir()
                if f.is_file() and (not include or fnmatch.fnmatch(f.name, include))
            ]

        for filepath in search_files:
            if len(results) >= max_results:
                break
            try:
                lines = filepath.read_text(encoding="utf-8", errors="replace").splitlines()
            except Exception:
                continue

            file_matches = []
            for i, line in enumerate(lines, 1):
                if regex.search(line):
                    match_info: Dict[str, Any] = {"line": i, "text": line.strip()}
                    if context_lines > 0:
                        start = max(0, i - 1 - context_lines)
                        end = min(len(lines), i + context_lines)
                        match_info["context"] = [
                            {"line": j + 1, "text": lines[j].strip()}
                            for j in range(start, end)
                        ]
                    file_matches.append(match_info)

            if file_matches:
                results.append({
                    "file": str(filepath.relative_to(base)),
                    "matches": file_matches,
                    "match_count": len(file_matches),
                })

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"results": results, "total_matches": sum(r["match_count"] for r in results)},
        )

    async def _op_copy(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        src = self._resolve_and_check(params["path"], context)
        dst = self._resolve_and_check(params["destination"], context)

        if not src.exists():
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NOT_FOUND,
                    f"Source not found: {params['path']}",
                ),
            )

        if src.is_dir():
            shutil.copytree(str(src), str(dst))
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src), str(dst))

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"source": str(src), "destination": str(dst)},
        )

    async def _op_move(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        src = self._resolve_and_check(params["path"], context)
        dst = self._resolve_and_check(params["destination"], context)

        if not src.exists():
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NOT_FOUND,
                    f"Source not found: {params['path']}",
                ),
            )

        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"source": str(src), "destination": str(dst)},
        )

    async def _op_delete(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        target = self._resolve_and_check(params["path"], context)
        if not target.exists():
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NOT_FOUND,
                    f"Not found: {params['path']}",
                ),
            )

        if target.is_dir():
            shutil.rmtree(str(target))
        else:
            target.unlink()

        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"deleted": str(target)},
        )

    async def _op_mkdir(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        target = self._resolve_and_check(params["path"], context)
        target.mkdir(parents=True, exist_ok=True)
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={"created": str(target)},
        )

    async def _op_stat(
        self, params: Dict[str, Any], context: ToolContext
    ) -> ToolResult:
        target = self._resolve_and_check(params["path"], context)
        if not target.exists():
            return ToolResult(
                status=ResultStatus.FAILURE,
                error=ToolError(
                    ToolErrorCode.NOT_FOUND,
                    f"Not found: {params['path']}",
                ),
            )

        st = target.stat()
        return ToolResult(
            status=ResultStatus.SUCCESS,
            data={
                "path": str(target),
                "type": "dir" if target.is_dir() else "file",
                "size": st.st_size,
                "created": st.st_ctime,
                "modified": st.st_mtime,
                "accessed": st.st_atime,
                "mode": oct(st.st_mode),
            },
        )
