import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const service = await readFile(new URL('./src/services/superAdminService.js', import.meta.url), 'utf8');
const page = await readFile(new URL('./src/pages/super-admin/SuperAdminHome.jsx', import.meta.url), 'utf8');

assert.match(service, /super-admin\/dashboard\?\$\{params\.toString\(\)\}/);
assert.match(service, /token/);
assert.match(page, /24h/);
assert.match(page, /7d/);
assert.match(page, /30d/);
assert.match(page, /value: 'all'/);
assert.match(page, /Refresh now/);
assert.match(page, /Every 30 seconds/);
assert.match(page, /window\.clearInterval/);
assert.match(page, /Order value \(not payments collected\)/);
assert.match(page, /role="alert"/);
assert.match(page, /role="status"/);
assert.match(page, /Users by role/);
console.log('[PASS] Super Admin dashboard API, period, refresh, polling, accessibility and payment-label contract');
