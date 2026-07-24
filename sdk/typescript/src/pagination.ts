/**
 * Pagination utilities for the Multi-Agent Engineering System SDK.
 *
 * Provides cursor-based and offset-based pagination with an async iterator
 * interface for easy consumption of large result sets.
 *
 * @example
 * ```ts
 * import { Paginator } from "@multi-agent/sdk";
 *
 * const paginator = new Paginator(
 *   (page) => client.prompts.list({ page, pageSize: 50 }),
 * );
 *
 * // Async iterator
 * for await (const prompt of paginator) {
 *   console.log(prompt.name);
 * }
 *
 * // Collect all pages
 * const allPrompts = await paginator.all();
 * ```
 */

import type { PaginatedResponse } from "./types.js";

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

export interface PageFetcher<T> {
  (page: number, pageSize: number): Promise<PaginatedResponse<T>>;
}

export interface CursorPageFetcher<T> {
  (cursor?: string, pageSize?: number): Promise<{
    items: T[];
    nextCursor?: string;
    hasMore: boolean;
  }>;
}

export interface PaginatorOptions {
  pageSize?: number;
  maxPages?: number;
  maxItems?: number;
  /** Continue on page errors or throw. Default: throw. */
  continueOnError?: boolean;
}

export interface PaginatorStats {
  pagesLoaded: number;
  itemsLoaded: number;
  errors: number;
  durationMs: number;
}

// ---------------------------------------------------------------------------
// Offset-based paginator
// ---------------------------------------------------------------------------

/**
 * Paginate through offset-based API endpoints using an async iterator.
 *
 * @example
 * ```ts
 * const paginator = new Paginator(
 *   (page, pageSize) => client.prompts.list({ page, pageSize }),
 *   { pageSize: 50 },
 * );
 *
 * for await (const prompt of paginator) {
 *   console.log(prompt.name);
 * }
 * ```
 */
export class Paginator<T> implements AsyncIterable<T> {
  private readonly fetcher: PageFetcher<T>;
  private readonly pageSize: number;
  private readonly maxPages: number;
  private readonly maxItems: number;
  private readonly continueOnError: boolean;

  constructor(fetcher: PageFetcher<T>, opts?: PaginatorOptions) {
    this.fetcher = fetcher;
    this.pageSize = opts?.pageSize ?? 20;
    this.maxPages = opts?.maxPages ?? Infinity;
    this.maxItems = opts?.maxItems ?? Infinity;
    this.continueOnError = opts?.continueOnError ?? false;
  }

  [Symbol.asyncIterator](): AsyncIterator<T> {
    return this.iterate();
  }

  /**
   * Collect all items across all pages.
   *
   * @returns Array of all items.
   */
  async all(): Promise<T[]> {
    const items: T[] = [];
    for await (const item of this) {
      items.push(item);
    }
    return items;
  }

  /**
   * Get stats about a pagination run without collecting items.
   */
  async stats(): Promise<PaginatorStats> {
    const start = Date.now();
    let pagesLoaded = 0;
    let itemsLoaded = 0;
    let errors = 0;
    let page = 1;

    while (page <= this.maxPages && itemsLoaded < this.maxItems) {
      try {
        const result = await this.fetcher(page, this.pageSize);
        pagesLoaded++;
        itemsLoaded += result.items.length;

        if (result.items.length < this.pageSize || page >= result.meta.totalPages) break;
        page++;
      } catch {
        errors++;
        if (!this.continueOnError) break;
        page++;
      }
    }

    return {
      pagesLoaded,
      itemsLoaded,
      errors,
      durationMs: Date.now() - start,
    };
  }

  private async *iterate(): AsyncGenerator<T> {
    let page = 1;
    let totalItems = 0;

    while (page <= this.maxPages && totalItems < this.maxItems) {
      try {
        const result = await this.fetcher(page, this.pageSize);

        for (const item of result.items) {
          if (totalItems >= this.maxItems) return;
          yield item;
          totalItems++;
        }

        if (result.items.length < this.pageSize || page >= result.meta.totalPages) break;
        page++;
      } catch (err) {
        if (this.continueOnError) {
          page++;
          continue;
        }
        throw err;
      }
    }
  }
}

// ---------------------------------------------------------------------------
// Cursor-based paginator
// ---------------------------------------------------------------------------

/**
 * Paginate through cursor-based API endpoints using an async iterator.
 *
 * @example
 * ```ts
 * const cursor = new CursorPaginator(
 *   (nextCursor) => client.memory.list({ cursor: nextCursor, pageSize: 100 }),
 * );
 *
 * for await (const entry of cursor) {
 *   console.log(entry.key);
 * }
 * ```
 */
export class CursorPaginator<T> implements AsyncIterable<T> {
  private readonly fetcher: CursorPageFetcher<T>;
  private readonly pageSize: number;
  private readonly maxItems: number;
  private readonly continueOnError: boolean;

  constructor(fetcher: CursorPageFetcher<T>, opts?: { pageSize?: number; maxItems?: number; continueOnError?: boolean }) {
    this.fetcher = fetcher;
    this.pageSize = opts?.pageSize ?? 50;
    this.maxItems = opts?.maxItems ?? Infinity;
    this.continueOnError = opts?.continueOnError ?? false;
  }

  [Symbol.asyncIterator](): AsyncIterator<T> {
    return this.iterate();
  }

  async all(): Promise<T[]> {
    const items: T[] = [];
    for await (const item of this) {
      items.push(item);
    }
    return items;
  }

  private async *iterate(): AsyncGenerator<T> {
    let cursor: string | undefined;
    let totalItems = 0;
    let hasMore = true;

    while (hasMore && totalItems < this.maxItems) {
      try {
        const result = await this.fetcher(cursor, this.pageSize);

        for (const item of result.items) {
          if (totalItems >= this.maxItems) return;
          yield item;
          totalItems++;
        }

        cursor = result.nextCursor;
        hasMore = result.hasMore;
      } catch (err) {
        if (this.continueOnError) {
          hasMore = false;
          continue;
        }
        throw err;
      }
    }
  }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * Auto-paginate any list endpoint that returns PaginatedResponse.
 * Discovers whether the API uses offset or cursor pagination.
 *
 * @example
 * ```ts
 * const allPrompts = await autoPaginate(
 *   (page) => client.prompts.list({ page, pageSize: 100 }),
 * );
 * ```
 */
export async function autoPaginate<T>(
  fetcher: PageFetcher<T>,
  opts?: PaginatorOptions & { pageSize?: number },
): Promise<T[]> {
  const paginator = new Paginator<T>(fetcher, opts);
  return paginator.all();
}

/**
 * Collect the first N items from a paginated endpoint.
 *
 * @param fetcher - Page fetcher function.
 * @param count - Maximum number of items to collect.
 * @param pageSize - Items per page.
 * @returns Array of at most `count` items.
 */
export async function take<T>(
  fetcher: PageFetcher<T>,
  count: number,
  pageSize = 20,
): Promise<T[]> {
  const paginator = new Paginator<T>(fetcher, { pageSize, maxItems: count });
  return paginator.all();
}
