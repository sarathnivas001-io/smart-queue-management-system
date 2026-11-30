/** Regression coverage for the monetary field names in OrderItemResponse. */
import { formatOrderItemAmounts } from './src/utils/orderItemAmounts.js';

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

// Mirrors backend/app/schemas/order.py: OrderItemResponse.
const apiItem = {
  id: 72,
  order_id: 18,
  menu_item_id: 339,
  item_name_snapshot: 'Acceptance Test Item',
  unit_price: '25.00',
  quantity: 2,
  subtotal: '50.00',
  notes: null,
};

const formatted = formatOrderItemAmounts(apiItem);
assert(formatted.unitPrice === '25.00', 'API unit_price is formatted from decimal string');
assert(formatted.subtotal === '50.00', 'API subtotal is formatted from decimal string');

const malformed = formatOrderItemAmounts({ unit_price: undefined, subtotal: 'invalid' });
assert(malformed.unitPrice === '-', 'Missing unit price has a safe display fallback');
assert(malformed.subtotal === '-', 'Invalid subtotal has a safe display fallback');
assert(!JSON.stringify(formatted).includes('NaN'), 'Valid API response does not render NaN');

console.log(`\nOrder item amount regression: ${passed} passed, ${failed} failed`);
if (failed > 0) process.exitCode = 1;
