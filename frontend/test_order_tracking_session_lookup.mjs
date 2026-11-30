/** Regression coverage for non-error active-session discovery in order tracking. */
import { readFileSync } from 'node:fs';
import { listSessions } from './src/services/canteenService.js';
import { fetchAllPages } from './src/services/paginationUtils.js';

const component = readFileSync(new URL('./src/pages/customer/OrderTracking.jsx', import.meta.url), 'utf8');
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

const originalFetch = globalThis.fetch;
let observedUrl = '';
let observedAuthorization = '';
globalThis.fetch = async (url, options = {}) => {
  observedUrl = String(url);
  observedAuthorization = options.headers?.Authorization || '';
  return new Response(JSON.stringify({ items: [], total: 0, page: 1, size: 1, pages: 0 }), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  });
};

try {
  const response = await listSessions(67, 143, {
    token: 'isolated-test-token',
    status: 'ACTIVE',
    page: 1,
    size: 1,
  });
  assert(response.items.length === 0, 'A counter without an active session returns an empty page');
  assert(
    observedUrl.endsWith('/api/v1/canteens/67/counters/143/sessions?page=1&size=1&status=ACTIVE'),
    'Active-session discovery uses the paginated session route and filters by ACTIVE',
  );
  assert(observedAuthorization === 'Bearer isolated-test-token', 'Session discovery retains Bearer authentication');
  assert(
    /fetchAllPages\([\s\S]*?canteenService\.listCanteens/.test(component) &&
      /fetchAllPages\([\s\S]*?canteenService\.listCounters/.test(component),
    'Order tracking searches every paginated canteen and counter instead of stopping at page one',
  );
  assert(
    /canteenService\.listSessions\(c\.id,\s*cnt\.id,\s*\{[\s\S]*?status:\s*'ACTIVE'/.test(component) &&
      !/canteenService\.getActiveSession\(c\.id,\s*cnt\.id/.test(component),
    'Order tracking uses non-404 active-session lists while scanning counters',
  );

  let requestedPages = 0;
  const allPages = await fetchAllPages(async (page, size) => {
    requestedPages++;
    return page === 1
      ? { items: [{ id: 1 }], total: 2, page: 1, size, pages: 2 }
      : { items: [{ id: 2 }], total: 2, page: 2, size, pages: 2 };
  }, { pageSize: 1 });
  assert(allPages.items.map((item) => item.id).join(',') === '1,2', 'The shared pagination helper traverses every page');
  assert(requestedPages === 2, 'Session context discovery can reach records beyond the first page');
} finally {
  globalThis.fetch = originalFetch;
}

console.log(`\nOrder tracking session lookup regression: ${passed}/${passed + failed} passed`);
if (failed > 0) process.exitCode = 1;
