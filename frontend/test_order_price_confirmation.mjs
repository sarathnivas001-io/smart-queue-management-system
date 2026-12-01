/** Checkout contract regression: customer confirmation is sent, server totals remain response-driven. */
import { createOrder } from './src/services/orderService.js';

let passed = 0;
let failed = 0;
function assert(condition, message) {
  if (condition) { console.log(`[PASS] ${message}`); passed++; }
  else { console.error(`[FAIL] ${message}`); failed++; }
}

let captured;
const originalFetch = globalThis.fetch;
globalThis.fetch = async (_url, options) => {
  captured = options;
  return {
    status: 201,
    ok: true,
    headers: { get: () => 'application/json' },
    json: async () => ({ total_amount: '24.68', items: [{ unit_price: '12.34', quantity: 2, subtotal: '24.68' }] }),
  };
};

try {
  const response = await createOrder({
    canteenId: 1,
    counterId: 2,
    sessionId: 3,
    orderData: { items: [{ menu_item_id: 4, quantity: 2, confirmed_unit_price: '12.34' }] },
    idempotencyKey: 'checkout-price-confirmation-test',
  });
  const body = JSON.parse(captured.body);
  assert(body.items[0].confirmed_unit_price === '12.34', 'Checkout sends the customer-confirmed decimal value');
  assert(response.total_amount === '24.68' && response.items[0].subtotal === '24.68', 'Confirmation screen receives backend unit price and subtotal fields');
  assert(captured.headers['Idempotency-Key'] === 'checkout-price-confirmation-test', 'Checkout keeps the idempotency contract');

  let missingRejected = false;
  try {
    await createOrder({ canteenId: 1, counterId: 2, sessionId: 3, orderData: { items: [{ menu_item_id: 4, quantity: 1 }] }, idempotencyKey: 'missing-price' });
  } catch (error) { missingRejected = /customer-confirmed unit price/i.test(error.message); }
  assert(missingRejected, 'Checkout refuses to submit an item without a confirmed price');
} finally {
  globalThis.fetch = originalFetch;
}

console.log(`\nCheckout price confirmation regression: ${passed} passed, ${failed} failed`);
if (failed) process.exitCode = 1;
