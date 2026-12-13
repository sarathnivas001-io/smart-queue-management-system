import { readFileSync } from 'node:fs';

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

const delay = () => new Promise((resolve) => setImmediate(resolve));
const originals = {
  fetch: globalThis.fetch,
  WebSocket: globalThis.WebSocket,
  setTimeout: globalThis.setTimeout,
  clearTimeout: globalThis.clearTimeout,
  setInterval: globalThis.setInterval,
  clearInterval: globalThis.clearInterval,
  consoleWarn: console.warn,
  apiBaseUrl: process.env.VITE_API_BASE_URL,
  backendBaseUrl: process.env.VITE_BACKEND_BASE_URL,
  wsBaseUrl: process.env.VITE_WS_BASE_URL,
};

const issuedTickets = [];
const ticketRequests = [];
const timerQueue = [];
const diagnosticMessages = [];
const warningMessages = [];

class FakeWebSocket {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSING = 2;
  static CLOSED = 3;
  static instances = [];

  constructor(url) {
    this.url = String(url);
    this.readyState = FakeWebSocket.CONNECTING;
    FakeWebSocket.instances.push(this);
  }

  send() {}

  close(code = 1000, reason = '') {
    this.readyState = FakeWebSocket.CLOSED;
    this.onclose?.({ code, reason });
  }
}

try {
  process.env.VITE_API_BASE_URL = 'https://api.example.test/api/v1';
  process.env.VITE_BACKEND_BASE_URL = 'https://api.example.test';
  process.env.VITE_WS_BASE_URL = 'wss://api.example.test/ws';
  globalThis.WebSocket = FakeWebSocket;
  globalThis.setTimeout = (callback, delayMs) => {
    const timer = { callback, delayMs, cleared: false };
    timerQueue.push(timer);
    return timer;
  };
  globalThis.clearTimeout = (timer) => { if (timer) timer.cleared = true; };
  globalThis.setInterval = () => ({ interval: true });
  globalThis.clearInterval = () => {};
  console.warn = (...args) => warningMessages.push(args.join(' '));
  globalThis.fetch = async (url, options = {}) => {
    ticketRequests.push({ url: String(url), method: options.method, authorization: options.headers?.Authorization });
    const ticket = `SYNTHETIC-TICKET-${ticketRequests.length}`;
    issuedTickets.push(ticket);
    return new Response(JSON.stringify({ ticket, expires_in: 60 }), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  };

  const { createWebSocketConnection } = await import('./src/services/websocketService.js');
  const acknowledgements = [];
  const statuses = [];
  const connection = createWebSocketConnection({
    token: 'synthetic-access-token',
    onStatusChange: (status) => statuses.push(status),
    onConnected: (info) => acknowledgements.push(info),
    onError: (error) => diagnosticMessages.push(error?.message || String(error)),
  });

  await delay();
  const firstSocket = FakeWebSocket.instances[0];
  assert(Boolean(firstSocket), 'Initial authenticated connection attempt creates a WebSocket');
  assert(ticketRequests.length === 1, 'Initial connection obtains one REST-issued ticket');
  assert(
    ticketRequests[0]?.url === 'https://api.example.test/api/v1/ws/ticket' &&
      ticketRequests[0]?.method === 'POST' &&
      ticketRequests[0]?.authorization === 'Bearer synthetic-access-token',
    'Ticket request uses the existing authenticated ticket endpoint',
  );
  assert(
    new URL(firstSocket.url).pathname === '/ws' &&
      new URL(firstSocket.url).searchParams.get('ticket') === issuedTickets[0],
    'WebSocket URL preserves the configured path and carries the issued ticket',
  );

  firstSocket.readyState = FakeWebSocket.OPEN;
  firstSocket.onopen?.();
  assert(
    !statuses.includes('connected'),
    'Transport open alone does not mark the authenticated WebSocket connected',
  );
  firstSocket.onmessage?.({ data: JSON.stringify({ type: 'connected', user_id: 41 }) });
  firstSocket.onmessage?.({ data: JSON.stringify({ type: 'connected', user_id: 41 }) });
  assert(
    statuses.at(-1) === 'connected' && acknowledgements.length === 1 && acknowledgements[0].reconnected === false,
    'First authenticated acknowledgement marks the connection and is handled exactly once',
  );

  firstSocket.onerror?.({ message: firstSocket.url });
  firstSocket.readyState = FakeWebSocket.CLOSED;
  firstSocket.onclose?.({ code: 1008, reason: issuedTickets[0] });
  assert(
    diagnosticMessages.length === 1 && !diagnosticMessages[0].includes(issuedTickets[0]) &&
      warningMessages.every((message) => !message.includes(issuedTickets[0])),
    'Connection failure and policy diagnostics never include the ticket value',
  );
  const reconnectTimer = timerQueue.find((timer) => !timer.cleared);
  reconnectTimer?.callback();
  await delay();

  const secondSocket = FakeWebSocket.instances[1];
  assert(Boolean(secondSocket) && ticketRequests.length === 2, 'Reconnect creates a new attempt and requests a fresh ticket');
  assert(
    issuedTickets.length === 2 && issuedTickets[0] !== issuedTickets[1] &&
      new URL(secondSocket.url).searchParams.get('ticket') === issuedTickets[1],
    'Each reconnect attempt uses its own single-use ticket',
  );
  secondSocket.readyState = FakeWebSocket.OPEN;
  secondSocket.onopen?.();
  secondSocket.onmessage?.({ data: JSON.stringify({ type: 'connected', user_id: 41 }) });
  assert(
    acknowledgements.length === 2 && acknowledgements[1].reconnected === true,
    'Reconnect reconciliation is triggered only after authenticated acknowledgement',
  );

  connection.close();
  assert(statuses.at(-1) === 'disconnected', 'Manual close ends the connection lifecycle cleanly');

  const sources = {
    hook: readFileSync(new URL('./src/hooks/useOrderUpdates.js', import.meta.url), 'utf8'),
    history: readFileSync(new URL('./src/pages/customer/OrderHistory.jsx', import.meta.url), 'utf8'),
    tracking: readFileSync(new URL('./src/pages/customer/OrderTracking.jsx', import.meta.url), 'utf8'),
    canteen: readFileSync(new URL('./src/pages/customer/CanteenDetail.jsx', import.meta.url), 'utf8'),
    staff: readFileSync(new URL('./src/context/StaffContext.jsx', import.meta.url), 'utf8'),
  };
  assert(
    /onReconnect:\s*reconcileAfterReconnect/.test(sources.history) && /listMyOrders/.test(sources.history),
    'Customer order history reconciles through its existing REST list after reconnect',
  );
  assert(
    /onReconnect:\s*reconcileAfterReconnect/.test(sources.tracking) && /getOrderDetails/.test(sources.tracking) && /getQueueStatus/.test(sources.tracking),
    'Customer order tracking reconciles order and queue state through existing REST routes',
  );
  assert(
    /onReconnect:\s*reconcileAfterReconnect/.test(sources.canteen) && /getCanteenDiscoveryData/.test(sources.canteen) && /queue\.updated/.test(sources.canteen),
    'Customer counter cards reconcile queue metrics and retain live queue events',
  );
  assert(
    /onConnected\s*:\s*\(/.test(sources.staff) && /refreshQueueAndSessionRef\.current/.test(sources.staff),
    'Staff reconnect refreshes the existing scoped session and queue REST state',
  );
  assert(
    /refreshState\.inFlight/.test(sources.hook) && /refreshState\.pending/.test(sources.hook),
    'Reconnect refreshes are coalesced while an earlier reconciliation is running',
  );
} catch (err) {
  console.error('[FAIL] WebSocket reconnect regression threw:', err?.stack || err);
  failed++;
} finally {
  globalThis.fetch = originals.fetch;
  globalThis.WebSocket = originals.WebSocket;
  globalThis.setTimeout = originals.setTimeout;
  globalThis.clearTimeout = originals.clearTimeout;
  globalThis.setInterval = originals.setInterval;
  globalThis.clearInterval = originals.clearInterval;
  console.warn = originals.consoleWarn;
  for (const key of ['VITE_API_BASE_URL', 'VITE_BACKEND_BASE_URL', 'VITE_WS_BASE_URL']) {
    delete process.env[key];
  }
  for (const [key, value] of Object.entries({
    VITE_API_BASE_URL: originals.apiBaseUrl,
    VITE_BACKEND_BASE_URL: originals.backendBaseUrl,
    VITE_WS_BASE_URL: originals.wsBaseUrl,
  })) {
    if (value !== undefined) process.env[key] = value;
  }
}

console.log(`\nWebSocket reconnect reconciliation regression: ${passed} passed, ${failed} failed`);
if (failed > 0) process.exitCode = 1;
