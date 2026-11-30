/** Regression guard for the admin menu page's counter service contract. */
import { readFileSync } from 'node:fs';

const component = readFileSync(new URL('./src/pages/admin/MenuManagement.jsx', import.meta.url), 'utf8');
const service = readFileSync(new URL('./src/services/canteenService.js', import.meta.url), 'utf8');

const checks = [
  [
    /canteenService\.listCounters\(activeCanteenId,\s*\{[\s\S]*?page,\s*size,\s*signal/s.test(component),
    'admin menu requests counters through listCounters with pagination and abort options',
  ],
  [
    /export async function listCounters\(canteenId,\s*\{\s*token,\s*page\s*=\s*1,\s*size\s*=\s*50,\s*signal\s*\}/.test(service),
    'canteen service exposes the matching paginated listCounters contract',
  ],
  [
    !/canteenService\.getCanteenCounters\(/.test(component),
    'admin menu does not call the nonexistent getCanteenCounters method',
  ],
];

let passed = 0;
for (const [condition, message] of checks) {
  if (!condition) {
    console.error(`[FAIL] ${message}`);
    process.exitCode = 1;
    continue;
  }
  console.log(`[PASS] ${message}`);
  passed++;
}

console.log(`\nAdmin menu service contract regression: ${passed}/${checks.length} passed`);
