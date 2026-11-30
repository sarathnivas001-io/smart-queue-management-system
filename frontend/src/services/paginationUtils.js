/**
 * Generic Pagination and Concurrency Utilities for SQMS Frontend Services.
 *
 * Implements Stage 9.10.2 Targeted Pagination Corrections:
 * - Robust multi-page traversal respecting backend PaginatedResponse schema: { items, total, page, size, pages }.
 * - Direct utilization of server-side totals (response.total) where supported.
 * - Full AbortSignal preservation across all requests.
 * - Bounded concurrency limiter (asyncPool) for multi-counter queries.
 * - Fault isolation for partial page retrieval failures.
 */

/**
 * Generic helper to fetch all items across all pages for a paginated endpoint.
 * Respects backend PaginatedResponse schema: { items, total, page, size, pages }.
 *
 * @template T
 * @param {Function} fetchPageFn - Async function (page, size, signal) => Promise<{ items: T[], total: number, page: number, size: number, pages: number }>
 * @param {Object} [options]
 * @param {number} [options.pageSize=100] - Items per page (default 100, max allowed by backend)
 * @param {AbortSignal} [options.signal] - Optional abort signal
 * @param {number} [options.maxPages=50] - Safeguard against infinite pagination loops
 * @param {boolean} [options.throwOnPartialError=true] - Whether to throw if a subsequent page fails
 * @returns {Promise<{ items: T[], total: number, isPartial: boolean, error?: Error }>}
 */
export async function fetchAllPages(
  fetchPageFn,
  { pageSize = 100, signal, maxPages = 50, throwOnPartialError = true } = {}
) {
  const allItems = [];
  let currentPage = 1;
  let totalCount = 0;
  let totalPages = 1;
  let isPartial = false;
  let partialError = null;

  while (currentPage <= totalPages && currentPage <= maxPages) {
    if (signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }

    try {
      const response = await fetchPageFn(currentPage, pageSize, signal);
      const items = response?.items || [];
      totalCount = response?.total ?? items.length;
      totalPages = response?.pages ?? Math.ceil(totalCount / pageSize);

      allItems.push(...items);

      // Termination checks: empty page or gathered all total items
      if (items.length === 0 || allItems.length >= totalCount) {
        break;
      }

      currentPage++;
    } catch (err) {
      if (signal?.aborted || err.name === 'AbortError') {
        throw err;
      }
      if (currentPage === 1 || throwOnPartialError) {
        throw err;
      }
      // If first page succeeded but subsequent page failed, record partial state
      isPartial = true;
      partialError = err;
      break;
    }
  }

  return {
    items: allItems,
    total: totalCount,
    isPartial,
    error: partialError,
  };
}

/**
 * Bounded concurrency executor for asynchronous tasks.
 * Ensures at most `concurrencyLimit` tasks run simultaneously.
 *
 * @template T, R
 * @param {number} concurrencyLimit - Maximum concurrent tasks (e.g. 5)
 * @param {T[]} items - Array of input items to process
 * @param {(item: T, index: number) => Promise<R>} iteratorFn - Async function to run on each item
 * @returns {Promise<PromiseSettledResult<R>[]>} Settled results of all tasks
 */
export async function asyncPoolSettled(concurrencyLimit, items, iteratorFn) {
  const results = new Array(items.length);
  const executing = new Set();

  for (let i = 0; i < items.length; i++) {
    const item = items[i];
    const index = i;

    const promise = (async () => {
      try {
        const value = await iteratorFn(item, index);
        results[index] = { status: 'fulfilled', value };
      } catch (reason) {
        results[index] = { status: 'rejected', reason };
      }
    })();

    executing.add(promise);
    const cleanup = () => executing.delete(promise);
    promise.then(cleanup, cleanup);

    if (executing.size >= concurrencyLimit) {
      await Promise.race(executing);
    }
  }

  // Wait for remaining in-flight tasks
  await Promise.all(executing);
  return results;
}
