"""Pagination helpers for the Multi-Agent Engineering System SDK.

Provides generic paginator classes that wrap the API's paginated responses
and expose a uniform interface for traversing pages.  Both synchronous and
asynchronous paginators are supported, plus an :class:`AutoPaginator` that
transparently fetches all pages.

Usage::

    from multi_agent.pagination import CursorPaginator, AutoPaginator

    # Synchronous cursor-based pagination
    paginator = CursorPaginator(
        fetch_fn=client._fetch_page,
        limit=50,
    )
    while paginator.has_next:
        page = paginator.next_page()
        for item in page:
            process(item)

    # Auto-fetch everything
    all_items = await AutoPaginator.fetchall(
        fetch_fn=client._fetch_page,
        limit=100,
    )
"""

from __future__ import annotations

import abc
import asyncio
from typing import Any, AsyncIterator, Generic, Iterator, TypeVar

T = TypeVar("T")


# ---------------------------------------------------------------------------
# Abstract base paginator
# ---------------------------------------------------------------------------

class Paginator(Generic[T]):
    """Base class for synchronous paginators.

    Subclasses implement :meth:`_fetch_page` to retrieve a single page from
    the API.  The base class provides :attr:`has_next`, :attr:`has_prev`,
    :meth:`next_page`, and :meth:`prev_page` for navigation.

    Type Parameters:
        T: The type of items returned by the paginator.

    Args:
        limit: Number of items per page.
    """

    def __init__(self, *, limit: int = 20) -> None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        self._limit = limit
        self._has_next: bool = True
        self._has_prev: bool = False
        self._page: int = 1
        self._total_pages: int | None = None

    # -- abstract interface -------------------------------------------------

    @abc.abstractmethod
    def _fetch_page(self, page: int, limit: int) -> tuple[list[T], dict[str, Any]]:
        """Fetch a single page of results.

        Args:
            page: 1-indexed page number.
            limit: Number of items per page.

        Returns:
            A tuple of ``(items, meta)`` where *meta* may contain keys
            like ``total``, ``total_pages``, ``has_next``, ``has_prev``.
        """
        ...

    # -- public interface ---------------------------------------------------

    @property
    def page(self) -> int:
        """Current page number (1-indexed)."""
        return self._page

    @property
    def limit(self) -> int:
        """Items per page."""
        return self._limit

    @property
    def has_next(self) -> bool:
        """True if there are more pages after the current one."""
        return self._has_next

    @property
    def has_prev(self) -> bool:
        """True if there are pages before the current one."""
        return self._has_prev

    @property
    def total_pages(self) -> int | None:
        """Total number of pages, if known."""
        return self._total_pages

    def next_page(self) -> list[T]:
        """Fetch and return the next page of results.

        Returns:
            List of items on the next page.

        Raises:
            StopIteration: If there are no more pages.
        """
        if not self._has_next:
            raise StopIteration("No more pages")
        items, meta = self._fetch_page(self._page, self._limit)
        self._apply_meta(meta)
        self._page += 1
        return items

    def prev_page(self) -> list[T]:
        """Fetch and return the previous page of results.

        Returns:
            List of items on the previous page.

        Raises:
            StopIteration: If there is no previous page.
        """
        if not self._has_prev:
            raise StopIteration("No previous pages")
        self._page = max(1, self._page - 1)
        items, meta = self._fetch_page(self._page, self._limit)
        self._apply_meta(meta)
        return items

    def _apply_meta(self, meta: dict[str, Any]) -> None:
        """Update navigation state from page metadata."""
        if "total_pages" in meta:
            self._total_pages = int(meta["total_pages"])
        if "has_next" in meta:
            self._has_next = bool(meta["has_next"])
        elif self._total_pages is not None:
            self._has_next = self._page < self._total_pages
        if "has_prev" in meta:
            self._has_prev = bool(meta["has_prev"])
        else:
            self._has_prev = self._page > 1

    def __iter__(self) -> Iterator[T]:
        """Iterate over all remaining pages, yielding individual items."""
        while self._has_next:
            for item in self.next_page():
                yield item

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(page={self._page}, "
            f"limit={self._limit}, has_next={self._has_next})"
        )


# ---------------------------------------------------------------------------
# Cursor-based paginator
# ---------------------------------------------------------------------------

class CursorPaginator(Paginator[T]):
    """Paginator that uses a cursor for page navigation.

    The cursor is typically an opaque string returned by the API.  Each page
    response includes the cursor for the next (and optionally previous) page.

    Args:
        fetch_fn: Callable that fetches a page.  Receives keyword arguments
            ``cursor`` (str | None) and ``limit`` (int), and returns a tuple
            ``(items, meta)``.  *meta* should contain ``next_cursor`` and
            optionally ``prev_cursor``.
        limit: Number of items per page.
        initial_cursor: Starting cursor (default ``None``).

    Example::

        def fetch(cursor=None, limit=20):
            data = client._request("GET", "/api/items", params={
                "cursor": cursor, "limit": limit,
            })
            return data["items"], {
                "next_cursor": data.get("next_cursor"),
                "prev_cursor": data.get("prev_cursor"),
            }

        paginator = CursorPaginator(fetch_fn=fetch, limit=50)
        for item in paginator:
            print(item)
    """

    def __init__(
        self,
        fetch_fn: Any,
        *,
        limit: int = 20,
        initial_cursor: str | None = None,
    ) -> None:
        super().__init__(limit=limit)
        self._fetch_fn = fetch_fn
        self._current_cursor: str | None = initial_cursor
        self._next_cursor: str | None = None
        self._prev_cursor: str | None = None

    def _fetch_page(self, page: int, limit: int) -> tuple[list[T], dict[str, Any]]:
        result = self._fetch_fn(cursor=self._current_cursor, limit=limit)
        if not isinstance(result, tuple) or len(result) != 2:
            raise TypeError(
                f"fetch_fn must return (items, meta), got {type(result)}"
            )
        items, meta = result
        self._next_cursor = meta.get("next_cursor")
        self._prev_cursor = meta.get("prev_cursor")
        return items, meta

    def next_page(self) -> list[T]:
        """Fetch the next page using the stored cursor."""
        if not self._has_next:
            raise StopIteration("No more pages")
        items, meta = self._fetch_page(self._page, self._limit)
        self._apply_meta(meta)
        # Update cursor state
        self._current_cursor = self._next_cursor
        self._has_next = self._next_cursor is not None
        self._has_prev = True
        self._page += 1
        return items

    def prev_page(self) -> list[T]:
        """Fetch the previous page using the stored cursor."""
        if not self._has_prev or self._prev_cursor is None:
            raise StopIteration("No previous pages")
        self._current_cursor = self._prev_cursor
        items, meta = self._fetch_page(self._page - 1, self._limit)
        self._apply_meta(meta)
        self._current_cursor = self._prev_cursor
        self._has_next = True
        self._has_prev = self._prev_cursor is not None and self._page > 1
        self._page -= 1
        return items

    def __repr__(self) -> str:
        return (
            f"CursorPaginator(page={self._page}, limit={self._limit}, "
            f"has_next={self._has_next})"
        )


# ---------------------------------------------------------------------------
# Page-based paginator
# ---------------------------------------------------------------------------

class PagePaginator(Paginator[T]):
    """Paginator that uses numeric page numbers.

    This is the simplest paginator for APIs that support ``page`` and
    ``page_size`` query parameters.

    Args:
        fetch_fn: Callable that fetches a page.  Receives keyword arguments
            ``page`` (int) and ``limit`` (int), and returns a tuple
            ``(items, meta)``.  *meta* should contain ``total`` and
            ``total_pages``.
        limit: Number of items per page.

    Example::

        def fetch(page=1, limit=20):
            data = client._request("GET", "/api/items", params={
                "page": page, "page_size": limit,
            })
            return data["items"], data["meta"]

        paginator = PagePaginator(fetch_fn=fetch, limit=25)
        for item in paginator:
            print(item)
    """

    def __init__(self, fetch_fn: Any, *, limit: int = 20) -> None:
        super().__init__(limit=limit)
        self._fetch_fn = fetch_fn

    def _fetch_page(self, page: int, limit: int) -> tuple[list[T], dict[str, Any]]:
        result = self._fetch_fn(page=page, limit=limit)
        if not isinstance(result, tuple) or len(result) != 2:
            raise TypeError(
                f"fetch_fn must return (items, meta), got {type(result)}"
            )
        return result

    def __repr__(self) -> str:
        return (
            f"PagePaginator(page={self._page}, limit={self._limit}, "
            f"has_next={self._has_next})"
        )


# ---------------------------------------------------------------------------
# Async paginator
# ---------------------------------------------------------------------------

class AsyncPaginator(Generic[T]):
    """Asynchronous paginator with ``async for`` support.

    Works identically to :class:`Paginator` but uses an async fetch function.

    Args:
        fetch_fn: Async callable that fetches a page.  Receives keyword
            arguments ``page`` (int) and ``limit`` (int), and returns a tuple
            ``(items, meta)``.
        limit: Number of items per page.

    Example::

        async def fetch(page=1, limit=20):
            data = await client._arequest("GET", "/api/items", params={
                "page": page, "page_size": limit,
            })
            return data["items"], data["meta"]

        paginator = AsyncPaginator(fetch_fn=fetch, limit=50)
        async for item in paginator:
            print(item)
    """

    def __init__(self, fetch_fn: Any, *, limit: int = 20) -> None:
        if limit < 1:
            raise ValueError("limit must be >= 1")
        self._fetch_fn = fetch_fn
        self._limit = limit
        self._page: int = 1
        self._has_next: bool = True
        self._has_prev: bool = False
        self._total_pages: int | None = None

    @property
    def page(self) -> int:
        return self._page

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def has_next(self) -> bool:
        return self._has_next

    @property
    def has_prev(self) -> bool:
        return self._has_prev

    @property
    def total_pages(self) -> int | None:
        return self._total_pages

    async def _fetch_page(self, page: int, limit: int) -> tuple[list[T], dict[str, Any]]:
        result = self._fetch_fn(page=page, limit=limit)
        if asyncio.iscoroutine(result):
            result = await result
        if not isinstance(result, tuple) or len(result) != 2:
            raise TypeError(
                f"fetch_fn must return (items, meta), got {type(result)}"
            )
        return result

    def _apply_meta(self, meta: dict[str, Any]) -> None:
        if "total_pages" in meta:
            self._total_pages = int(meta["total_pages"])
        if "has_next" in meta:
            self._has_next = bool(meta["has_next"])
        elif self._total_pages is not None:
            self._has_next = self._page < self._total_pages
        if "has_prev" in meta:
            self._has_prev = bool(meta["has_prev"])
        else:
            self._has_prev = self._page > 1

    async def next_page(self) -> list[T]:
        """Fetch and return the next page asynchronously."""
        if not self._has_next:
            raise StopAsyncIteration("No more pages")
        items, meta = await self._fetch_page(self._page, self._limit)
        self._apply_meta(meta)
        self._page += 1
        return items

    async def prev_page(self) -> list[T]:
        """Fetch and return the previous page asynchronously."""
        if not self._has_prev:
            raise StopAsyncIteration("No previous pages")
        self._page = max(1, self._page - 1)
        items, meta = await self._fetch_page(self._page, self._limit)
        self._apply_meta(meta)
        return items

    def __aiter__(self) -> AsyncPaginator[T]:
        return self

    async def __anext__(self) -> T:
        if not self._has_next:
            raise StopAsyncIteration
        if not hasattr(self, "_current_items") or not self._current_items:
            try:
                self._current_items = await self.next_page()
            except StopAsyncIteration:
                raise
            self._current_index = 0
        item = self._current_items[self._current_index]
        self._current_index += 1
        if self._current_index >= len(self._current_items):
            self._current_items = []
        return item

    def __repr__(self) -> str:
        return (
            f"AsyncPaginator(page={self._page}, limit={self._limit}, "
            f"has_next={self._has_next})"
        )


# ---------------------------------------------------------------------------
# Auto paginator (fetch all)
# ---------------------------------------------------------------------------

class AutoPaginator(Generic[T]):
    """Transparently fetches all pages, yielding individual items.

    Wraps a synchronous :class:`Paginator` and provides :meth:`fetchall`
    (sync), :meth:`afetchall` (async), plus ``__iter__`` / ``__aiter__``
    protocols.

    Args:
        fetch_fn: Callable that fetches a page.  Signature depends on the
            pagination strategy; see :class:`PagePaginator` or
            :class:`CursorPaginator`.
        limit: Number of items per page.
        strategy: Pagination strategy (``"page"`` or ``"cursor"``).

    Example::

        # Collect all items
        all_items = AutoPaginator.fetchall(
            fetch_fn=my_fetch,
            limit=100,
            strategy="page",
        )

        # Or iterate lazily
        for item in AutoPaginator(fetch_fn=my_fetch, limit=50):
            process(item)
    """

    def __init__(
        self,
        fetch_fn: Any,
        *,
        limit: int = 20,
        strategy: str = "page",
    ) -> None:
        self._fetch_fn = fetch_fn
        self._limit = limit
        self._strategy = strategy

    def _make_paginator(self) -> Paginator[T]:
        if self._strategy == "cursor":
            return CursorPaginator(self._fetch_fn, limit=self._limit)
        return PagePaginator(self._fetch_fn, limit=self._limit)

    def _make_async_paginator(self) -> AsyncPaginator[T]:
        return AsyncPaginator(self._fetch_fn, limit=self._limit)

    def fetchall(self) -> list[T]:
        """Synchronously fetch all pages and return all items as a list.

        Returns:
            A flat list of all items across all pages.

        Example::

            items = AutoPaginator(
                fetch_fn=my_fetch,
                limit=100,
            ).fetchall()
            print(f"Got {len(items)} items total")
        """
        result: list[T] = []
        for item in self._make_paginator():
            result.append(item)
        return result

    async def afetchall(self) -> list[T]:
        """Asynchronously fetch all pages and return all items as a list.

        Returns:
            A flat list of all items across all pages.

        Example::

            items = await AutoPaginator(
                fetch_fn=my_async_fetch,
                limit=100,
            ).afetchall()
            print(f"Got {len(items)} items total")
        """
        result: list[T] = []
        async for item in self._make_async_paginator():
            result.append(item)
        return result

    def __iter__(self) -> Iterator[T]:
        """Iterate over all items across all pages (synchronous)."""
        for item in self._make_paginator():
            yield item

    def __aiter__(self) -> AsyncIterator[T]:
        """Iterate over all items across all pages (asynchronous)."""
        return self._make_async_paginator()

    @classmethod
    def fetchall(
        cls,
        fetch_fn: Any,
        *,
        limit: int = 20,
        strategy: str = "page",
    ) -> list[T]:
        """Convenience classmethod to fetch all items in one call.

        Args:
            fetch_fn: Page-fetching callable.
            limit: Items per page.
            strategy: ``"page"`` or ``"cursor"``.

        Returns:
            All items as a flat list.
        """
        return cls(fetch_fn, limit=limit, strategy=strategy).fetchall()

    @classmethod
    async def afetchall(
        cls,
        fetch_fn: Any,
        *,
        limit: int = 20,
        strategy: str = "page",
    ) -> list[T]:
        """Async convenience classmethod to fetch all items in one call.

        Args:
            fetch_fn: Async page-fetching callable.
            limit: Items per page.
            strategy: ``"page"`` or ``"cursor"``.

        Returns:
            All items as a flat list.
        """
        return await cls(fetch_fn, limit=limit, strategy=strategy).afetchall()

    def __repr__(self) -> str:
        return (
            f"AutoPaginator(strategy={self._strategy!r}, limit={self._limit})"
        )


__all__ = [
    "Paginator",
    "CursorPaginator",
    "PagePaginator",
    "AsyncPaginator",
    "AutoPaginator",
]
