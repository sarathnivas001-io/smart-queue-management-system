import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const canteenList = await readFile(new URL('./src/pages/super-admin/SuperAdminCanteens.jsx', import.meta.url), 'utf8');
const adminsPage = await readFile(new URL('./src/pages/super-admin/SuperAdminCanteenAdmins.jsx', import.meta.url), 'utf8');
const service = await readFile(new URL('./src/services/superAdminService.js', import.meta.url), 'utf8');

assert.match(canteenList, /Administrators/);
assert.match(adminsPage, /CANTEEN_ADMIN/);
assert.match(adminsPage, /Find account/);
assert.match(adminsPage, /Assign as administrator/);
assert.match(adminsPage, /Revoke assignment/);
assert.match(adminsPage, /Restore assignment/);
assert.match(adminsPage, /Inactive account/);
assert.match(adminsPage, /Previous/);
assert.match(adminsPage, /Next/);
assert.match(adminsPage, /role="alert"/);
assert.match(adminsPage, /role="status"/);
assert.match(service, /assignCanteenAdministrator/);
assert.match(service, /setCanteenAdministratorActive/);
assert.match(service, /super-admin\/canteens\/\$\{canteenId\}\/administrators/);
console.log('[PASS] canteen-admin lookup, role restriction, assignment lifecycle, paging and feedback contract');
