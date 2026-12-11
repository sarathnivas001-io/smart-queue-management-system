import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import counterDisplayName from './src/utils/counterDisplayName.js';

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
const overview = read('./src/pages/admin/CanteenOverview.jsx');
const operations = read('./src/operations-experience.css');
const tokens = read('./src/design-system.css');
const shell = read('./src/components/DashboardShell.jsx');
const counters = read('./src/pages/admin/CounterManagement.jsx');
const staff = read('./src/pages/admin/StaffManagement.jsx');
const modalShell = read('./src/components/ModalShell.jsx');
const modalFiles = [
  './src/components/admin/CreateCategoryModal.jsx',
  './src/components/admin/CreateMenuItemModal.jsx',
  './src/components/admin/StartSessionModal.jsx',
  './src/components/admin/CloseSessionConfirmModal.jsx',
  './src/components/admin/EditCategoryModal.jsx',
  './src/components/admin/EditStaffAssignmentModal.jsx',
  './src/components/admin/EditMenuItemModal.jsx',
];

assert.match(overview, /className="[^"]*\bcanteen-overview-resource-grid\b[^"]*"/);
assert.match(overview, /className="[^"]*\bcanteen-overview-metric-grid\b[^"]*"/);
assert.match(overview, /className="[^"]*\bcanteen-overview-records-grid\b[^"]*"/);
assert.match(operations, /\.canteen-overview-page \.canteen-overview-metrics\s*\{[^}]*display: grid;[^}]*gap: var\(--sqms-space-4\)/s);
assert.match(operations, /\.canteen-overview-resource-grid\s*\{[^}]*grid-template-columns: repeat\(2, minmax\(0, 1fr\)\);[^}]*gap: var\(--sqms-space-5\)/s);
assert.match(operations, /\.canteen-overview-metric-grid\s*\{[^}]*grid-template-columns: repeat\(4, minmax\(0, 1fr\)\)/s);
assert.match(operations, /@media \(max-width: 1020px\)[\s\S]*?\.canteen-overview-metric-grid\s*\{\s*grid-template-columns: repeat\(2, minmax\(0, 1fr\)\)/);
assert.match(operations, /@media \(max-width: 760px\)[\s\S]*?\.canteen-overview-resource-grid\s*\{\s*grid-template-columns: minmax\(0, 1fr\)/);
assert.match(tokens, /--sqms-space-6:\s*24px/);
assert.match(tokens, /--sqms-brand:\s*#1d4ed8/);
assert.match(tokens, /--sqms-bg:\s*#f1f5f9/);
assert.match(tokens, /html\[data-theme="dark"\][\s\S]*?--sqms-brand:\s*#60a5fa/);
assert.match(tokens, /html\[data-theme="dark"\][\s\S]*?--sqms-bg:\s*#0b1120/);
assert.match(tokens, /html\[data-theme="dark"\][\s\S]*?--sqms-surface:\s*#152238/);
assert.match(tokens, /^\.grid\s*\{\s*display: grid;/m);
assert.match(tokens, /^\.gap-4\s*\{\s*gap: var\(--sqms-space-4\);/m);
assert.match(shell, /portalLabel && portalLabel !== workspaceName/);
assert.match(shell, /aria-label=\{sidebarCollapsed \? 'Expand navigation' : 'Collapse navigation'\}/);
assert.match(shell, /panelCollapse|panelExpand/);
assert.match(counters, /<section className="counter-filter-toolbar" aria-label="Filter counters">/);
assert.doesNotMatch(counters, /portal-card-box counter-filter-toolbar/);
assert.doesNotMatch(counters, /counter-filter-toolbar[^\n]*\bmb-\d+\b/);
assert.match(operations, /\.counter-management-page\s*\{[^}]*display: grid;[^}]*gap: var\(--sqms-space-4\)/);
assert.match(operations, /\.counter-management-page\.sqms-admin-page \.portal-content-header\s*\{[^}]*margin-bottom: 0/);
assert.match(operations, /\.counter-filter-toolbar\s*\{[^}]*display: grid;[^}]*grid-template-columns: minmax\(0, 420px\) auto;[^}]*justify-content: space-between;[^}]*align-items: center/);
assert.doesNotMatch(operations, /\.counter-filter-toolbar\s*\{[^}]*min-height:/);
assert.match(operations, /\.counter-search-field\s*\{[^}]*width: 100%;[^}]*min-width: 0;[^}]*max-width: 520px/);
assert.match(staff, /className="portal-card-box staff-filter-toolbar mb-6"/);
assert.match(operations, /\.staff-filter-toolbar\s*\{[^}]*display: grid;[^}]*grid-template-columns: minmax\(240px, 1fr\) minmax\(115px, auto\) minmax\(170px, 1\.1fr\) auto/);
assert.match(operations, /\.staff-search-input-wrap\s*\{[^}]*position: relative/);
assert.equal(counterDisplayName({ counter_number: 1, name: 'Counter 1 - Hot Beverages' }), 'Hot Beverages');
assert.equal(counterDisplayName({ counter_number: 2, name: 'Counter 2 — Juices and Milkshakes' }), 'Juices and Milkshakes');
assert.equal(counterDisplayName({ counter_number: 1, name: 'Counter 10 Express' }), 'Counter 10 Express');
assert.equal(counterDisplayName({ counter_number: 3, name: 'Tea Express' }), 'Tea Express');
assert.match(operations, /@media \(max-width: 420px\)[\s\S]*?\.sqms-dashboard-admin \.canteen-selector-wrapper\s*\{[^}]*width: 100%;[^}]*min-width: 0/);
assert.match(operations, /@media \(max-width: 420px\)[\s\S]*?\.sqms-dashboard-admin \.canteen-select-input\s*\{[^}]*flex: 1 1 0;[^}]*min-width: 0;[^}]*text-overflow: ellipsis/);
assert.match(modalShell, /createPortal\([\s\S]*?document\.body/);
assert.match(modalShell, /document\.body\.style\.overflow = 'hidden'/);
assert.match(modalShell, /document\.addEventListener\('keydown', handleKeyDown, true\)/);
assert.match(modalShell, /const first = items\[0\];[\s\S]*?const last = items\[items\.length - 1\]/);
assert.match(modalShell, /previousFocus\.focus\(\{ preventScroll: true \}\)/);
for (const path of modalFiles) {
  assert.doesNotMatch(read(path), /window\.addEventListener\('keydown'/);
}

console.log('Admin workspace spacing, palette, headers and filter toolbar guards passed');
