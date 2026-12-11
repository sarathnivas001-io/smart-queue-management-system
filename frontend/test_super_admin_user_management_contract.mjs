import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const page = await readFile(new URL('./src/pages/super-admin/SuperAdminUsers.jsx', import.meta.url), 'utf8');
const service = await readFile(new URL('./src/services/superAdminService.js', import.meta.url), 'utf8');
const routes = await readFile(new URL('./src/App.jsx', import.meta.url), 'utf8');

assert.match(routes, /path="users" element=\{<SuperAdminUsers \/>\}/);
assert.match(page, /Search name or email/);
assert.match(page, /Create account/);
assert.match(page, /Initial password/);
assert.match(page, /createGlobalUser/);
assert.match(page, /All roles/);
assert.match(page, /All statuses/);
assert.match(page, /Apply filters/);
assert.match(page, /Deactivate/);
assert.match(page, /Activate/);
assert.match(page, /window\.confirm/);
assert.match(page, /role="alert"/);
assert.match(page, /role="status"/);
assert.match(service, /listGlobalUsers/);
assert.match(service, /createGlobalUser/);
assert.match(service, /setGlobalUserRole/);
assert.match(service, /setGlobalUserActive/);
assert.match(service, /super-admin\/users\/\$\{userId\}\/status/);
console.log('[PASS] global user search, role/status filters, lifecycle confirmation and service route contract');
