import { getPostLoginPath, USER_ROLES } from './src/utils/authUtils.js';

let passed = 0;
let failed = 0;
function assert(condition, message) {
  if (condition) { console.log(`[PASS] ${message}`); passed++; }
  else { console.error(`[FAIL] ${message}`); failed++; }
}

assert(getPostLoginPath(USER_ROLES.STAFF, '/staff/queue') === '/staff/queue', 'Staff returns to the requested staff page');
assert(getPostLoginPath(USER_ROLES.CANTEEN_ADMIN, '/staff/queue') === '/admin', 'Canteen admin goes to admin portal from a staff return path');
assert(getPostLoginPath(USER_ROLES.CANTEEN_ADMIN, '/staff') === '/admin', 'Canteen admin goes to admin portal from the staff portal root');
assert(getPostLoginPath(USER_ROLES.CANTEEN_ADMIN, '/admin/canteens/4/menu') === '/admin/canteens/4/menu', 'Canteen admin retains an intended admin page');
assert(getPostLoginPath(USER_ROLES.CUSTOMER, '/customer/orders') === '/customer/orders', 'Other roles retain authorized intended destinations');
assert(getPostLoginPath(USER_ROLES.CANTEEN_ADMIN, '/staffing') === '/staffing', 'Paths outside the staff portal are not treated as staff return paths');

console.log(`\nLogin role redirect regression: ${passed} passed, ${failed} failed`);
if (failed) process.exitCode = 1;
