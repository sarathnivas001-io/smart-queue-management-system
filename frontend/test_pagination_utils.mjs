/**
 * Test Suite for frontend pagination & concurrency utilities (Stage 9.10.2).
 * Verifies fetchAllPages, asyncPoolSettled, AbortSignal cancellation, and partial failure isolation.
 */

import { fetchAllPages, asyncPoolSettled } from './src/services/paginationUtils.js';

let passed = 0;
let failed = 0;

function assert(condition, message) {
  if (condition) {
    console.log(`[PASS] ${message}`);
    passed++;
  } else {
    console.error(`[FAIL] ${message}`);
    failed++;
  }
}

async function runTests() {
  console.log('======================================================================');
  console.log('Frontend Pagination & Concurrency Utility Unit Tests');
  console.log('======================================================================\n');

  // Test 1: Single page response (items < pageSize)
  console.log('--- Test 1: Single Page Traversal ---');
  const mockSinglePage = async (page, size) => ({
    items: [{ id: 1 }, { id: 2 }, { id: 3 }],
    total: 3,
    page: 1,
    size: 100,
    pages: 1,
  });
  const res1 = await fetchAllPages(mockSinglePage, { pageSize: 100 });
  assert(res1.items.length === 3, 'Single page returns exact item count (3)');
  assert(res1.total === 3, 'Single page total matches (3)');
  assert(!res1.isPartial, 'Single page is not marked partial');

  // Test 2: Multi-page traversal (> 100 items spanning 3 pages)
  console.log('\n--- Test 2: Multi-Page Traversal (>100 items across 3 pages) ---');
  const totalItems = 250;
  const mockMultiPage = async (page, size) => {
    const start = (page - 1) * size;
    const end = Math.min(start + size, totalItems);
    const items = [];
    for (let i = start; i < end; i++) {
      items.push({ id: i + 1, is_active: (i + 1) % 2 === 0 });
    }
    return {
      items,
      total: totalItems,
      page,
      size,
      pages: Math.ceil(totalItems / size),
    };
  };

  const res2 = await fetchAllPages(mockMultiPage, { pageSize: 100 });
  assert(res2.items.length === 250, 'Multi-page fetched all 250 items without truncation');
  assert(res2.total === 250, 'Multi-page total matches (250)');
  const activeCount = res2.items.filter((item) => item.is_active).length;
  assert(activeCount === 125, 'Active items counted correctly across all pages (125)');

  // Test 3: AbortSignal cancellation before/during fetch
  console.log('\n--- Test 3: AbortSignal Cancellation ---');
  const controller = new AbortController();
  controller.abort(); // already aborted

  let abortCaught = false;
  try {
    await fetchAllPages(mockMultiPage, { pageSize: 100, signal: controller.signal });
  } catch (err) {
    if (err.name === 'AbortError') {
      abortCaught = true;
    }
  }
  assert(abortCaught, 'fetchAllPages aborts immediately when AbortSignal is triggered');

  // Test 4: In-flight AbortSignal cancellation on page 2
  console.log('\n--- Test 4: In-Flight AbortSignal Cancellation on Page 2 ---');
  const controller2 = new AbortController();
  let inFlightAbortCaught = false;
  const mockAbortOnPage2 = async (page, size, signal) => {
    if (page === 2) {
      controller2.abort();
    }
    if (signal?.aborted) {
      throw new DOMException('Aborted', 'AbortError');
    }
    return {
      items: [{ id: page }],
      total: 3,
      page,
      size: 1,
      pages: 3,
    };
  };

  try {
    await fetchAllPages(mockAbortOnPage2, { pageSize: 1, signal: controller2.signal });
  } catch (err) {
    if (err.name === 'AbortError') {
      inFlightAbortCaught = true;
    }
  }
  assert(inFlightAbortCaught, 'fetchAllPages aborts cleanly during mid-flight page traversal');

  // Test 5: Partial failure isolation (subsequent page fails, throwOnPartialError=false)
  console.log('\n--- Test 5: Partial Failure Isolation ---');
  const mockPartialFail = async (page, size) => {
    if (page === 2) {
      throw new Error('Network timeout on page 2');
    }
    return {
      items: [{ id: 1 }, { id: 2 }],
      total: 10,
      page: 1,
      size: 2,
      pages: 5,
    };
  };

  const res5 = await fetchAllPages(mockPartialFail, { pageSize: 2, throwOnPartialError: false });
  assert(res5.items.length === 2, 'First page items preserved despite page 2 error');
  assert(res5.isPartial === true, 'Result is marked as isPartial: true');
  assert(res5.error?.message === 'Network timeout on page 2', 'Partial error captured cleanly');

  // Test 6: Bounded Concurrency asyncPoolSettled
  console.log('\n--- Test 6: Bounded Concurrency asyncPoolSettled ---');
  let activeConcurrency = 0;
  let maxObservedConcurrency = 0;
  const testItems = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10];

  const results = await asyncPoolSettled(3, testItems, async (item) => {
    activeConcurrency++;
    maxObservedConcurrency = Math.max(maxObservedConcurrency, activeConcurrency);
    await new Promise((r) => setTimeout(r, 20));
    activeConcurrency--;
    if (item === 5) {
      throw new Error('Item 5 synthetic error');
    }
    return item * 10;
  });

  assert(maxObservedConcurrency <= 3, `Concurrency bounded to maximum of 3 (observed: ${maxObservedConcurrency})`);
  assert(results.length === 10, 'All 10 items processed');
  assert(results[0].status === 'fulfilled' && results[0].value === 10, 'Item 1 fulfilled with 10');
  assert(results[4].status === 'rejected' && results[4].reason.message === 'Item 5 synthetic error', 'Item 5 error isolated cleanly');
  assert(results[9].status === 'fulfilled' && results[9].value === 100, 'Item 10 fulfilled with 100');

  // Test 7: Empty collection handling
  console.log('\n--- Test 7: Empty Collection Handling ---');
  const mockEmpty = async () => ({
    items: [],
    total: 0,
    page: 1,
    size: 100,
    pages: 0,
  });
  const res7 = await fetchAllPages(mockEmpty, { pageSize: 100 });
  assert(res7.items.length === 0, 'Empty response returns empty array');
  assert(res7.total === 0, 'Empty response total is 0');
  assert(!res7.isPartial, 'Empty response is not marked partial');

  console.log('\n======================================================================');
  console.log(`TOTAL UTILITY TESTS: ${passed} passed, ${failed} failed`);
  console.log('======================================================================');
  if (failed > 0) process.exit(1);
}

runTests().catch((err) => {
  console.error('Test suite uncaught error:', err);
  process.exit(1);
});
