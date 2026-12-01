import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const page = await readFile(new URL('./src/pages/super-admin/SuperAdminCanteens.jsx', import.meta.url), 'utf8');
const service = await readFile(new URL('./src/services/canteenService.js', import.meta.url), 'utf8');

assert.match(page, /Create a canteen/);
assert.match(page, /Save changes/);
assert.match(page, /Search name, code or location/);
assert.match(page, /All statuses/);
assert.match(page, /Deactivate/);
assert.match(page, /Activate/);
assert.match(page, /Confirm deactivation/);
assert.match(page, /outstanding orders/);
assert.match(page, /role="alert"/);
assert.match(page, /role="status"/);
assert.match(service, /export async function createCanteen/);
assert.match(service, /export async function updateCanteen/);
assert.match(service, /queryParams\.set\('search'/);
assert.match(service, /queryParams\.set\('is_active'/);
assert.doesNotMatch(page, /permanently delete|delete canteen/i);
console.log('[PASS] Super Admin canteen create, search/filter, edit, lifecycle and no-delete contract');
