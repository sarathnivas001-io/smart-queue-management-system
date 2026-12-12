# SQMS Changelog

## 2026-12-12 - Safe cloud demo initialization tooling (local verification complete; hosted execution not performed)

- Added fail-closed Neon target verification requiring an explicitly supplied process-level direct URL, endpoint/branch/database/role identity, current repository Alembic head, strict asyncpg TLS certificate/hostname checks, and operator confirmation of the Neon Console branch mapping. No migration is run by either cloud utility. Cloud bootstrap preserves the existing local workflow, disables SQL echo in cloud mode, keeps hidden Argon2 password entry and the existing active-Super-Admin/audit controls, and refuses to promote an existing Customer.
- Added an atomic synthetic demo seeder with read-only preflight/dry-run, explicit cloud execution opt-ins and typed confirmation, transaction-scoped advisory locking, stable demo identifiers, existing audit-log records, and an external private manifest. It creates two canteens, two Canteen Admins with MANAGER assignments, four counters, four STAFF/OPERATOR accounts, ten categories, twenty menu items, two new Customers plus the explicitly identified existing hosted integration Customer, and four zero-token active sessions. It seeds no orders, never changes/deletes existing users, and reruns verify owned rows without resetting account state, session status/tokens, or order history. Passwords and hashes are absent from the manifest/output.
- Added 20 focused checks (19 static/target guards and one disposable-PostgreSQL lifecycle scenario). The run passed 20/20 on local `sqms_test_cloud_demo_20261212_04`, freshly migrated to `4e2d91b6a701`; it covered dry-run no-write behavior, rollback, concurrent initialization, idempotence, prepared-manifest recovery, scope/count integrity, Customer preservation, secret-free manifest output, and session/order-history preservation. The existing Super Admin role-governance suite passed 9/9 pass markers. Missing cloud opt-ins were verified to stop both commands before target access. The four task-created test databases were removed after confirming no active sessions; `sqms_local` and retained databases were preserved. No Neon, Upstash, Render, migration, or hosted-data operation was performed.
- Updated README and deployment readiness notes with owner-reported hosted URLs, backend readiness/Redis Pub/Sub and eight Customer integration checks, while clearly keeping full hosted acceptance and production readiness pending. Added manifest/credential ignore patterns. The protected application acceptance and Stage 12.2 reports are unchanged; Stage 12.2 remains deferred and G18/G19 remain unverified for production.
- Python compilation and `git diff --check` passed (Git emitted only LF-to-CRLF advisories). No frontend code changed, so frontend build/regression checks were not rerun. No commit or push was made.

## 2026-12-12 - Secure Render proxy compatibility (implemented; staging pending)

- Added explicit `direct`, `trusted_cidrs`, and `render_conservative` proxy modes with strict CIDR, catch-all, wildcard, host, HTTPS URL, runtime-marker, and conflicting-mode validation. Production `FORWARDED_ALLOW_IPS` accepts only loopback IP literals; wildcard is rejected. Local development defaults remain direct.
- Centralized HTTP/WebSocket client identity. `render_conservative` ignores X-Forwarded-For and uses the socket peer; Uvicorn must use `--no-proxy-headers`. HTTPS/WSS scope is derived from the validated Render external URL, never X-Forwarded-Proto. Login, shared rate limits, metrics authorization, and WebSocket admission use the same peer policy.
- Added exact WebSocket Origin validation outside development, before ticket processing; valid signed, short-lived, Redis single-use tickets and existing role/assignment checks remain independent. Metrics must be disabled in Render mode. No order/queue, database schema, UI, authentication policy, or rate-limit threshold was changed.
- Added the proxy-security suite to the standard runner; the current inventory is now 61 suites (52 backend, 9 frontend), including the previously added database-configuration suite. The full runner was not repeated because this was targeted security work; affected integration and unit suites were executed separately.
- Targeted verification totaled 120 `[PASS]` results: 112 across `test_proxy_security.py` (7), `test_stage10_rate_limit_policy.py` (8), `test_stage8_reliability.py` (26), `test_stage9_10_websocket_security.py` (16), and `test_stage9_10_security_matrix.py` (55), plus 8 metrics-security functions run directly with an explicit pass marker each because pytest is not installed. The three isolated live suites all exited 0. Alembic upgraded only `sqms_test_render_proxy_20261212_01` to `4e2d91b6a701` (11 public tables). Python compilation and `git diff --check` passed (Git emitted only LF-to-CRLF advisories).
- Live test API on loopback port 18122 was stopped. Existing Memurai remains running; isolated logical DB14 returned PING, zero keys and zero task-channel subscribers. No flush operation was used. Raw run logs remain in ignored `.tmp/render-proxy-verification-20261212/`; no credentials were recorded in progress evidence.
- Render configuration and a bounded, measurable staging checklist are documented in `docs/PORTFOLIO_DEPLOYMENT_READINESS.md`. No Render resource was created or deployed. Actual edge redirect/TLS/HSTS, WSS, private-network ingress behavior, and peer-bucket capacity are unverified; therefore G18 has no production-capacity pass and G19 remains BLOCKED. Stage 12.2 remains deferred and unaccepted; `STAGE_12_2_REPORT.md` hash remains protected.
- Test inventory reconciliation: the consolidated runner is 61 suites (52 backend, 9 frontend). Four of the separate 13-script frontend inventory are outside that runner; prior 13/13 results are historical and frontend scripts were not rerun because no frontend files changed.

## 2026-12-11 - Portfolio deployment preparation

- Reworked the portfolio README with project purpose, actual roles/workflows, architecture, local setup, public environment-variable guidance, recorded verification, existing screenshot links, and current limitations.
- Added `docs/PORTFOLIO_DEPLOYMENT_READINESS.md` with a source-based Render/Neon/Upstash compatibility assessment, current free-tier constraints, GitHub/history review findings, a proposed synthetic demo-access model, production G18/G19 requirements, exact environment-variable needs, and a gated deployment sequence.
- Replaced the local-looking PostgreSQL password in `backend/.env.example` with a placeholder. Private `.env` files and local demo credentials remain ignored.
- No business logic, authorization, UI, database, monitoring configuration, cloud resource, payment plan, Git remote, or deployment was changed. No platform blueprint was added while service hostnames and trusted proxy ranges remain unresolved. Stage 12.2 remains deferred and unaccepted; its protected report hash is unchanged.
- Verification: documentation paths/screenshots exist; local `.env` and temporary credentials are ignored; `git diff --check` passed. Full Git-history secret scanning and hosted-provider smoke checks remain pending; no build or regression rerun was needed because application code was not changed.

## 2026-12-11 - Stage 12.2 resume attempt (blocked; checkpoint preserved)

- Verified the protected STAGE_12_2_REPORT.md SHA-256 before and after the attempt: 18DE0B0F4F691FA8F36324D1D3341B882A52D74CD9DBAC6DF0BC3084D0D31138.
- Authorized Ubuntu WSL access succeeded. Read-only validation passed for the isolated PostgreSQL test database. Started a separate WSL Redis process on loopback port 6381 with persistence disabled; DB 12 returned PONG and zero keys. Existing Windows Memurai and its DB 0 were untouched.
- The isolated backend on [private address]:18117 returned healthy/ready, with the isolated database and Redis connected. Windows /metrics returned 403 and WSL /metrics returned 200. Prometheus config and rule files passed promtool: 16 recording rules and 20 alert rules.
- The first bounded monitoring startup stopped its task-owned Prometheus process after readiness timed out; diagnosis found the task-created WSL link pointed to the extracted directory instead of the Prometheus binary. The link was corrected. The next startup was refused by the script's memory guard at 1.90 GiB. Memory after cleanup varied from 1.90 to 2.451 GiB, so the stable 2 GiB prerequisite is not met.
- Exact-identity cleanup stopped the task-owned backend and temporary Redis; the startup script stopped Prometheus and restored the original [] target. Ports 18117, 6381, 9090 and 3002 are closed. Existing listeners on 18116 and 3001, PostgreSQL, Windows Memurai, and unrelated records were preserved. No Grafana process, dashboard visual review, browser screenshot, or regression suite ran; no application business records were created or changed.
- Stage 12.2 remains IN PROGRESS - NOT ACCEPTED. Resume after the user frees enough memory for available physical memory to remain stably at or above 2 GiB. Details: monitoring/results/stage_12_2/resume_attempt_20261211.json. No UI source was changed and Stage 12.3/Milestone 13 did not start.

## 2026-12-11 - Final homepage hero adjustments (implementation complete; visual acceptance pending)

- Set the landing hero/stage to at least `100svh` (with `100vh` fallback), vertically centered its content, and scaled the headline with a responsive `clamp()` up to 120px on wide desktops. Added a mobile-specific size clamp to keep both lines within narrow screens. Existing blue/violet headline gradient, backgrounds, top-right theme control, CTAs, smooth scrolling and section destinations remain intact.
- No login, authenticated page, route behavior, or monitoring files changed. Monitoring Stage 12.2 was not resumed.
- Verification: production build passed (`npm.cmd run build -- --outDir .build-check/home-hero-adjustments-20261211`; Vite 6.4.6, 116 modules; CSS 174.52 kB; JS 201.80 kB); targeted homepage and theme layout regression scripts passed; `git diff --check` passed. Full 13-script suite was not repeated for this CSS-only adjustment. Browser visual review/screenshots remain pending.

## 2026-12-11 - Final public page cleanup (implementation complete; visual acceptance pending)

- Homepage `/`: removed the illustrative customer/kitchen preview and hero brand label. Kept the headline and registration/sign-in actions. Positioned the accessible Light/Dark toggle in the top-right with responsive viewport spacing.
- Simplified the landing footer to concise campus-dining/copyright text and Features/How it works links. It now spans the viewport with aligned content on desktop and a stacked layout on mobile; non-home public footer actions are retained.
- Login `/login`: set the password input to full width with the same 48px height, box sizing and alignment as Email. The existing right-side eye button remains centered inside the field and retains Show/Hide behavior.
- Extended existing homepage/theme regression guards. Verification: `npm.cmd run build -- --outDir .build-check/final-public-cleanup-20261211` passed (Vite 6.4.6; 116 modules; CSS 174.45 kB; JS 201.80 kB); all 13 frontend regression scripts passed; `git diff --check` passed. Two order scripts emitted expected fallback API URL warnings. Browser theme/viewport rendering and screenshots were unavailable; manual review remains pending. Authenticated UI and Stage 12.2 were not changed; protected report SHA remains unchanged.

## 2026-12-11 - Final homepage, login and theme refinements (implementation complete; visual acceptance pending)

- Removed the separate public homepage header. Added the Smart Queue brand and compact accessible theme toggle inside the hero; Sign In and Create Account remain available in the hero, and public section links remain in the footer.
- Centered the login/register card in a single responsive column over a page-wide abstract blue/violet backdrop. Changed the login label to Email, placed an accessible eye Show/Hide button inside the password field, shortened the registration prompt to "New here? Create account", and removed the duplicate auth-header account CTA. Existing login validation, API behavior and role redirects are unchanged.
- Removed System theme and monitor icon from the shared switcher. Light is the default; only saved Light/Dark values are accepted. The early HTML bootstrap maps any old/invalid stored preference to Light before React starts and persists it, preventing a system-theme flash. Existing blue/slate theme tokens and authenticated navigation/layout remain intact.
- Removed the obsolete split-auth column/story styles after confirming they had no remaining JSX callers. Updated the existing homepage/auth and theme regression guards. Verification: `npm.cmd run build -- --outDir .build-check/final-home-login-theme-20261211` passed (Vite 6.4.6; 116 modules; CSS 175.20 kB; JS 201.80 kB); all 13 frontend regression scripts passed; `git diff --check` passed. Two order checks emitted expected fallback API URL warnings. Browser access was unavailable, so no screenshots or rendered theme/viewport checks are claimed; manual visual acceptance remains pending. Monitoring Stage 12.2 was not resumed and its report remains unchanged at the protected SHA.

## 2026-12-11 - Homepage and login page redesign (implementation complete; manual visual acceptance pending)

- Redesigned the public home with a compact navigation header, centered campus-ordering hero, concise calls to action, reduced feature content, and an illustrative customer/kitchen preview. Replaced fabricated-looking sample order details with neutral preview labels.
- Replaced the split authentication story panel with a centered card over a soft abstract background. Login and registration remain visually consistent; theme controls stay accessible in the header. Login API submission, field validation, password visibility, registration behavior, route guards and role redirects are unchanged.
- Added isolated styles in `frontend/src/public-auth-experience.css`; authenticated application styling and approved blue/slate tokens are untouched.
- Verification: production build passed (`npm.cmd run build -- --outDir .build-check/public-auth-final-20261211`; Vite 6.4.6, 116 modules; CSS 177.33 kB; JS 202.06 kB); all 13 frontend regression scripts passed. Two order scripts emitted expected fallback API URL warnings. `git diff --check` passed. Browser host was unavailable, so no rendered theme/viewport inspection or screenshots are claimed; manual acceptance is pending. Monitoring Stage 12.2 was not resumed and its report remains unchanged at the protected SHA.

## 2026-12-11 - SQMS UI redesign manually accepted

- Counter Management cards now show each counter name, number, and operational status once. The shared formatter strips only a matching leading counter number; session state/name and Serving/Waiting values appear once, with unavailable values distinct from zero. Removed nonessential ID/date details and shortened card actions while preserving permissions and workflows.
- Completed a source-wide user-facing wording review across public/auth, Super Admin, canteen admin, staff, customer, and shared dialog views. Simplified confirmed redundant empty states, assignment errors, permission messages, and record labels; kept important operational warnings, validation, and price-change meaning. No APIs, stored values, roles, routes, or business logic changed.
- Verification: production build passed (`npm.cmd run build -- --outDir .build-check/final-wording-20261211`; Vite 6.4.6, 115 modules; CSS 164.10 kB; JS 202.07 kB); all 13 frontend regression scripts passed (zero failures; expected API-base fallback warnings in two scripts); `git diff --check` passed. The user manually reviewed the latest interface and approved these corrections. No browser automation or new screenshot was used for this record update. Stage 12.2 report remains unchanged at the protected SHA.

## 2026-12-11 - Manual acceptance follow-up: targeted UI corrections (implementation complete; visual acceptance pending)

- Reworked the active Service Sessions card into identity, queue metrics, and timing/actions regions; tightened Counter Availability cards and removed repeated counter-number prefixes when the stored name includes that same prefix. The underlying names, IDs, session metrics, permissions and actions are unchanged.
- Rebuilt the Staff Management filters as four direct toolbar controls (search, role, scope and status), positioned its search icon within the field, and aligned row actions. Simplified Assign Staff labels while preserving eligible-user lookup, assignment scope and role rules. Removed hash glyphs from visible record labels/IDs and shortened selected app-facing status, empty-state and error copy.
- Updated the existing admin layout regression guard for the new toolbar structure. No API, database, authentication, authorization, or business behavior changed.
- Verification: `npm.cmd run build -- --configLoader runner --outDir .build-check/ui-targeted-20261211` passed (Vite 6.4.6; 115 modules; CSS 164.10 kB; JS 202.07 kB); all 13 existing frontend regression scripts passed; `git diff --check` passed after removing trailing spaces from JSX labels (Git emitted LF-to-CRLF advisories). No browser was opened and no screenshot or visual acceptance is claimed; user manual reinspection remains pending. `STAGE_12_2_REPORT.md` remains unchanged at SHA-256 `18DE0B0F4F691FA8F36324D1D3341B882A52D74CD9DBAC6DF0BC3084D0D31138`.

## 2026-12-11 - Screenshot-based UI refinements (implementation complete; visual acceptance pending)

- Refined Service Sessions and Counter Availability card widths and content layout; shortened labels, removed duplicated counter prefixes in display where safely matched, aligned session timing/actions and removed hash prefixes from IDs.
- Simplified Start/Close Session and Assign Staff dialog wording, spacing and button/close control styling without changing token sequencing, assignment permissions or workflows.
- Fixed the Staff Management search icon placement and status segmented control; aligned table actions and rendered protected Manager assignment as a non-interactive badge.
- Corrected light-theme Queue Controls contrast with theme-token surfaces, concise queue copy and labels, visible warning icon and consistent unavailable metric display. Kept queue authorization and advancement behavior intact.
- Refined Super Admin canteen/user form and filter sizing, action alignment, and destructive action styling. Kept responsive navigation accessible with an independently scrollable sticky sidebar.
- Verification: Vite production build passed (114 modules; CSS 157.83 kB; JS 202.07 kB); all 13 frontend regression scripts passed; `git diff --check` passed with existing line-ending advisories. No browser checks or screenshots were performed; manual visual acceptance remains pending. See `artifacts/ui-redesign/verification-matrix.md`. Monitoring Stage 12.2 report unchanged.

## 2026-12-11 - Manual UI acceptance handoff

- Status: **Implementation completed - awaiting manual visual acceptance.** No further application changes or verification cycles were performed for this handoff. Startup configuration was inspected: `backend/.env` targets `sqms_local`, loopback PostgreSQL 5432 and Redis-compatible service 6379; rate limiting is enabled; CORS permits localhost and 127.0.0.1 on port 3000. `frontend/.env` points to API 8000 and WebSocket 8000, and Vite is configured for port 3000. PostgreSQL 18 and Memurai were running; API/frontend ports 8000/3000 were free.
- The isolated QA database `sqms_test_qa_20261201` remains separate and contains synthetic acceptance fixtures and retained QA records from prior testing. No database or account was changed in this handoff. The Monitoring Stage 12.2 report remains unchanged.
- The user will perform visual acceptance using the routes and viewport checklist in the handoff. Do not continue redesign work unless the user reports a specific visual defect.

## 2026-12-11 - Counter toolbar and shared modal correction (NOT ACCEPTED)

- Corrected Counter Management's compounded vertical spacing: the legacy `.portal-content` flex gap stacked with child `mb-*` margins, while a later admin header rule overrode the earlier zero-margin page selector. The page now uses one scoped 16px grid gap, removes those duplicate margins, and uses a specificity-safe header selector. The toolbar is content-sized with a 420px-capped search column on the left, status filters on the right, no fixed/minimum height, and a single-column mobile layout. Its approximately 61px desktop height is calculated from CSS dimensions, not browser-measured after the fix.
- Removed duplicate Escape listeners from seven dialogs already hosted by `ModalShell`; the shared shell now remains the sole Escape/focus-trap/body-scroll owner for those dialogs.
- Expanded the existing admin layout regression script with counter spacing/cascade and shared modal source guards. No API, business, authentication, authorization, schema or monitoring behavior changed.
- Verification: standard `npm.cmd run build` passed with the project's runner config loader (Vite 6.4.6, 114 modules; CSS 153.35 kB; JS 202.07 kB; output isolated under `.build-check/ui-redesign-standard-20261211`), all 13 existing frontend regression scripts passed, and `git diff --check` passed with line-ending advisories. The browser host was unavailable and headless Chrome exited before visual capture; no new screenshots or browser acceptance are claimed. Existing captures remain in `artifacts/ui-redesign/screenshots/` but predate these changes. See `artifacts/ui-redesign/verification-matrix.md`.
- `STAGE_12_2_REPORT.md` remains unchanged at SHA-256 `18DE0B0F4F691FA8F36324D1D3341B882A52D74CD9DBAC6DF0BC3084D0D31138`.

## 2026-12-10 — UI verification continuation (NOT ACCEPTED)

- Rebuilt Counter Management's filter wrapper after identifying the root cause: legacy `.portal-card-box` used column flex while the toolbar search field used a 300px flex basis, making the basis a large vertical size. The standalone grid toolbar now keeps search/icon left, status filters right and counter cards directly below. Staff filters now use their own grid. Global Users filters were visually inspected at mobile and desktop widths.
- Fixed the Canteen Admin selector's narrow-width sizing in the existing 420px breakpoint after observing the long canteen name push past header space. A 390.4px post-change mobile screenshot confirms that the selected label now remains within the header.
- Updated the standard frontend build script to use Vite's runner config loader. The default esbuild config-bundling path had returned parent-directory `Access is denied`; the exact OS/OneDrive cause was not isolated. Standard `npm.cmd run build` now passes without changing permissions or security settings (Vite 6.4.6, 114 modules, CSS 153.22 kB, JS 202.07 kB).
- Authenticated against the isolated QA database as Super Admin, Canteen Admin, Staff and Customer. Verified CORS/sign-in, role routing, logout, Global Users search/filter layout, theme selection and dark/light persistence, Add Counter modal Escape dismissal/focus restoration, Customer menu/cart and one QA order (token #1). Saved role/theme/workflow screenshots in `artifacts/ui-redesign/screenshots/`.
- Staff and Kitchen Orders screens fell back to REST/offline because the isolated backend had no installed WebSocket protocol library (`websockets`/`wsproto`). No dependency was installed; live WebSocket and kitchen order-state processing remain blocked. Full responsive widths, all role routes and remaining dialogs are still not verified; acceptance remains NOT ACCEPTED.
- Final checks: standard build passed; all 13 frontend regressions passed (117 checks); `git diff --check` passed with Git line-ending advisories. `STAGE_12_2_REPORT.md` remains unchanged at SHA-256 `18DE0B0F4F691FA8F36324D1D3341B882A52D74CD9DBAC6DF0BC3084D0D31138`. See `artifacts/ui-redesign/verification-matrix.md`.

## 2026-12-10 — UI redesign final verification attempt (NOT ACCEPTED)

- Resumed the authorized browser review. Visually inspected public home/sign-in and an existing Canteen Admin overview, staff roster/Assign Staff dialog, and Service Sessions page. Saved two JPEG screenshots under `artifacts/ui-redesign/screenshots/` (staff assignment dialog and service sessions, light theme, native screenshot size 1030×810).
- The Assign Staff dialog appeared centered with a full-view backdrop and accessible-looking header, body and footer. Deep keyboard/focus/scroll/validation behavior was not verified. The Service Sessions page showed its metrics and queue status in compact cards, with history below the visible fold.
- A prior available Counter Management view still showed the reported oversized filter container. No source correction was made during verification. Customer, Staff and Super Admin pages, other dialogs, dark theme, theme persistence, exact responsive widths, CRUD/order workflows and browser console/request capture remain unverified.
- The isolated QA database `sqms_test_qa_20261201` was seeded with synthetic admin/staff/customer and canteen/counter/category/item/session records. A Super Admin QA actor could not be created because the execution approval operation timed out. Initial browser login on the isolated origin showed a network error although backend logs recorded HTTP 200; CORS was restarted with an exact loopback origin, but sign-in was not rechecked. No production or development DB was targeted.
- Verification: `npm.cmd run build` failed while esbuild tried to access the workspace parent (`Access is denied`); fallback `node node_modules/vite/bin/vite.js build --configLoader runner` passed with Vite 6.4.6 / 114 modules / CSS 152.43 kB / JS 202.07 kB. All 13 frontend regression scripts passed (109 checks). `git diff --check` passed with Git LF-to-CRLF advisory warnings. The Stage 12.2 report SHA-256 remains `18DE0B0F4F691FA8F36324D1D3341B882A52D74CD9DBAC6DF0BC3084D0D31138`.
- **Final UI acceptance remains NOT ACCEPTED**; see `artifacts/ui-redesign/verification-matrix.md` for the page/role/theme/responsive evidence and limitations.

## 2026-12-10 — SQMS layout corrections and blue/slate palette (implemented; visual acceptance pending)

- Root causes confirmed in source: the legacy global stylesheet supplied dark fixed colors, theme tokens were duplicated between shared and redesign sheets, user filters relied on broad flex selectors, several dialogs used inconsistent wrappers (including `role="dialog"` on the backdrop), and active sessions reserved a fixed three-column grid. The earlier page sheet also styled dialogs by page scope, which cannot reach a portaled dialog.
- Centralized the light/dark core and semantic tokens in `design-system.css` (light `#F1F5F9 / #FFFFFF / #1D4ED8 / #0F172A`; dark `#0B1120 / #152238 / #60A5FA / #F8FAFC`) and removed duplicate palette/shared-control definitions from `application-redesign.css`. Updated shared navigation and the public/auth accent colors to use the same system. Primary controls use theme-appropriate foregrounds; status colors remain semantic.
- Added `ModalShell.jsx`: React Portal rendering, viewport-centered backdrop, scroll locking, Escape/backdrop dismissal, focus trap and restoration, accessible dialog semantics, responsive sizes and a single scrollable body with persistent header/actions. Migrated counter create/edit, staff assign/edit, category create/edit, menu item create/edit, session start/close, canteen deactivation and staff order cancellation dialogs.
- Restructured Global Users filters into a compact responsive search/role/status grid. Counter search/status controls now form a compact wrapping toolbar. Session and availability cards use content-responsive grids. Customer counter cards align to natural content height, and their queue metrics are compact horizontal tiles. Staff order session warnings now have an alert icon and theme-aware amber contrast. Menu price prefixes now stay inside the input.
- Updated the existing homepage/admin layout regression expectations to check the new approved palette.
- Modified files for this correction: `frontend/src/design-system.css`, `index.css`, `application-redesign.css`, `customer-experience.css`, `operations-experience.css`, `components/ModalShell.jsx`, admin modal components `CreateCounterModal.jsx`, `EditCounterModal.jsx`, `AssignStaffModal.jsx`, `EditStaffAssignmentModal.jsx`, `CreateCategoryModal.jsx`, `EditCategoryModal.jsx`, `CreateMenuItemModal.jsx`, `EditMenuItemModal.jsx`, `StartSessionModal.jsx`, `CloseSessionConfirmModal.jsx`, pages `CounterManagement.jsx`, `SessionManagement.jsx`, `CanteenOverview.jsx`, `StaffOrders.jsx`, `SuperAdminUsers.jsx`, `CanteenDetail.jsx`, `MenuBrowse.jsx`, `MenuItemDetail.jsx`, `OrderConfirmation.jsx`, `OrderHistory.jsx`, and frontend regressions `test_admin_overview_layout.mjs`, `test_homepage_hero_contract.mjs`.
- Verification: `npm.cmd run build -- --configLoader runner` passed (Vite 6.4.6; 114 modules; CSS 152.43 kB; JS 202.07 kB). All 13 `frontend/test_*.mjs` scripts passed (109 assertions/checks). `git diff --check` passed; Git emitted existing LF-to-CRLF advisories. No backend tests were run. Two order regression scripts emitted the existing missing-`VITE_*_BASE_URL` fallback warnings.
- Browser visual checks, exact 1920/1440/1280/1024/768/390 viewport checks, console capture, authenticated-role workflows and screenshots were not performed. The earlier user-initiated Computer Use stop remains respected. The implementation is source/build/regression verified, while visual acceptance remains pending; matrix: `artifacts/ui-redesign/verification-matrix.md`.
- `STAGE_12_2_REPORT.md` was not modified; SHA-256 remains `18DE0B0F4F691FA8F36324D1D3341B882A52D74CD9DBAC6DF0BC3084D0D31138`.

## 2026-12-10 — Phase 3 visual verification (partial; not accepted)

- Recovered a live integrated browser and inspected the public landing page and sign-in layout. The sign-in page was reviewed in light and dark themes; the dark theme switch visibly applied. Navigation from the landing page to sign-in worked. No form was submitted and no authenticated role was entered.
- Phase 3 remains incomplete: exact 1920/1440/1280/1024/768/390 px viewport checks, authenticated role pages, monitoring UI, browser console/network capture, and screenshot files are not verified. The Computer Use session was stopped by the physical Escape key. Chrome and Edge headless both exited before rendering; the browser host was unavailable. At that point frontend/API ports 3000/8000 were down. The frontend was restarted on 127.0.0.1:3000 for public inspection; no backend was started against the configured development database.
- Route and check statuses are recorded in `artifacts/ui-redesign/verification-matrix.md`. No screenshot files were saved. `STAGE_12_2_REPORT.md` was not edited; its final SHA-256 is `18DE0B0F4F691FA8F36324D1D3341B882A52D74CD9DBAC6DF0BC3084D0D31138`.
- Final verification: `npm.cmd run build -- --configLoader runner` passed (Vite 6.4.6; 113 modules; CSS 149.16 kB; JS 202.01 kB); all 13 frontend regression scripts exited 0; `git diff --check` exited 0. Two regressions emit the existing fallback API URL warnings. The diff check also reported existing LF-to-CRLF advisories.

## 2026-12-10 — UI redesign visual-audit follow-up (partial)

- During live inspection of Canteen Admin Counter Management and Category Management, found summary cards unbalanced at the current content width and category summary copy clipping. Added a responsive 2-column counter summary layout below 1240px and converted category summary tiles to explicit shared card styling. Unified design tokens and compact workspace styles remain in `frontend/src/application-redesign.css`.
- Verification: production build passed (113 modules; CSS 145.53 kB, JS 202.01 kB). All 13 frontend regression scripts passed; `git diff --check` passed. Browser visual review started in both light and dark themes, but the Windows desktop locked during review; no screenshots were retained. The six requested viewport sizes and other role pages remain unverified. Do not treat the redesign stage as accepted.

## 2026-12-10 — UI redesign responsive refinement

- Added explicit balanced summary grids for Canteen Overview, Counter Management, Staff Management and Service Sessions; expanded the active-session card across narrow workspaces; grouped Menu Management search and filters; and constrained the authentication layout and public header at smaller widths. Updated Counter, Category, Staff and Session pages with scoped responsive hooks.
- Live browser review covered Canteen Admin Overview, Counters, Staff, Categories, Menu and Service Sessions in light/dark themes, plus the public sign-in page in both themes. The session ended before confirming the final public-header breakpoint. The CUA screenshots were displayed during review but were not saved as files. Other role pages and the requested exact viewport widths remain pending.
- Final checks: `npm.cmd run build -- --configLoader runner` passed (113 modules; CSS 149.16 kB; JS 202.01 kB); all 13 frontend regression scripts passed. Two test scripts emitted the existing fallback API URL configuration warnings. No lint or type-check script is configured in `frontend/package.json`.

## 2026-12-10 — Super Admin account provisioning

- Added authenticated account creation to Global Users for CUSTOMER, STAFF, CANTEEN_ADMIN and SUPER_ADMIN roles. Public self-registration remains CUSTOMER-only. New accounts use existing Argon2 hashing; account creation and a password-free audit event commit together. Duplicate emails return HTTP 409. Canteen/staff assignments remain separate workflows.
- Verification: `backend/test_super_admin_role_governance.py` passed 9 assertions; `backend/test_super_admin_global_users.py` passed 3 assertions; `frontend/test_super_admin_user_management_contract.mjs` passed; Python compile and `git diff --check` passed. No live database or browser verification was performed.

This records verified workspace changes and checks, not reconstructed commits.

## 2026-12-04 — Milestone 12 Stage 12.1 observability foundation

- Added process-local Prometheus metrics, allowlisted `/metrics` exposure, liveness/readiness checks, configurable text/JSON UTC logging with request correlation and secret redaction, and Windows/POSIX process/host sampling.
- Added bounded HTTP, auth/rate-limit, PostgreSQL pool/query/transaction, Redis/PubSub, WebSocket, order/queue/session metrics. Metrics remain disabled by default; rate limiting and authorization behavior were retained.
- Targeted Stage 12.1 verification passed against isolated PostgreSQL and test-only `fakeredis`; all owned fixture rows were cleaned. A two-process local scrape smoke passed. Live Redis port 6381 was unavailable, so no live Redis integration is claimed. See `STAGE_12_1_REPORT.md`.

## 2026-12-03 — Application UI consistency follow-up

- Refined kitchen order empty states and filter accessibility; removed duplicate Counter Management navigation context; improved responsive counter filters and narrow admin header; removed the Service Session development badge and aligned its header; standardized shared modal overlay, sizing and scrolling; and tightened Global Users filter sizing.
- Preserved application behavior, API contracts, and authorization. All 13 existing frontend scripts passed (106 checks). Production build passed with 112 modules; CSS 138.96 kB and initial JS 202.01 kB (66.49 kB gzip). Protected route visual review remains pending because the local dev server was not reachable and QA sign-in is not configured.

## 2026-12-02 — Stage 11.4 measured frontend route splitting

- Converted portal layouts/pages to `React.lazy` route chunks. Final Vite build passed with initial entry JS 202.01 kB / 66.47 kB gzip versus 554.04 / 139.84 kB before; no >500 kB warning. 13 frontend scripts passed 110 checks.
- No backend or index changes were justified by the test-database query plans. Final integrity passed and historical fingerprints matched.
- Consolidated suite attempt was misconfigured (22/59 pass) and browser verification was unavailable. Stage 11.4 acceptance remains pending; no Stage 11.5 work started. See `STAGE_11_4_REPORT.md`.

## 2026-12-02 — Stage 11.3 multi-process WebSocket correctness

- Ran the existing real two-process Redis/WebSocket harness once on the isolated performance DB and WSL Redis DB1, with rate limits and an external memory guard enabled. Bidirectional event delivery, authorization/isolation, ticket replay protection, revocation, shared limits, subscriber reconnect and REST reconciliation passed.
- Final integrity passed and historical fingerprints matched. Sanitized task-owned worker logs and summary evidence are under `performance/results/stage_11_3/20261202-two-process-correctness/`.
- Connection-duration scaling, Redis server restart and slow-consumer scenarios were not measured; no performance target is claimed. Stage 11.3 mandatory correctness acceptance is complete; Stage 11.4 has not started.

## 2026-12-02 — Stage 11.2 correctness closure (revised acceptance)

- Owner revised acceptance to defer the 500-user sustained workload to Stage 11.5 because of the host memory constraint. No load workload was repeated.
- Final isolated DB integrity passed (3,757 orders/items/unique keys; zero violations); the original 695 order/item fingerprints match. Existing correctness evidence was reviewed and no missing or failed scenario was found.
- Consolidated regression was not run because available RAM was 1.48 GiB, below the established 2 GiB gate. Stage 11.2 is complete for correctness with that verification limitation documented; Stage 11.3/11.4 remain unstarted.

## 2026-12-02 — Stage 11.2 final gap closure attempt

- Diagnosed prior fixture-login HTTP 503s as redis-py default pool exhaustion caused by unbounded concurrent logins; confirmed pool cap 100, 2-second socket/connect timeouts and rate limiting still enabled. The helper now caps login concurrency at eight without changing application safeguards.
- The 10-user preflight passed and reconciled 10 HTTP 201 lifecycle responses to 10 unique PostgreSQL commits. The next 500-user authentication preparation stopped when the host memory guard rejected one login at 0.98 GiB available / 93.7% used; no 500-user order workload began.
- Final isolated integrity passed at 3,757 orders/items/idempotency keys with zero violations, and the original 695 order/item fingerprints still match. Stage 11.2 remains incomplete; the sustained 500-user tier and full regression gate remain pending. No Stage 11.3/11.4 work began. See `STAGE_11_2_REPORT.md` and `performance/results/stage_11_2/20261202-172625-gap-closure/`.

## 2026-12-02 — Stage 11.2 gap closure

- Corrected new-order requests against an existing closed session to HTTP 409 and synchronized the affected regression expectations and API contract. The isolated live contract regression passed all status/scope/auth/replay checks and showed no database mutation.
- Corrected Locust lifecycle accounting and final-stat exports; a 20-user validation reconciled 20 responses to 20 unique committed orders. Reworked Stage 11.2 resource sampling to stream timestamped process-tree data and corrected interval CPU sampling. A separate 10-user validation captured Uvicorn/Locust/PostgreSQL/host/Redis metrics and passed integrity.
- At that checkpoint, integrity passed at 3,747 orders/items/unique keys; 500-user fixture authentication exhausted the Redis pool, and the sustained order workload did not start. This entry's acceptance status is superseded by the revised criteria recorded above; the later attempt and final integrity are detailed in `STAGE_11_2_REPORT.md`.

## 2026-12-02 — Stage 11.2 partial performance results

- Reused the isolated `sqms_test_perf_20261202` database and WSL Redis without changing backend application behavior, development configuration, or Memurai. Added the Stage 11.2 HTTP/Locust harness and isolated synthetic fixture accounts/counters. Corrected the burst helper's required idempotency key and removed superseded duplicate harness methods.
- All six synchronized order bursts through 500 in-flight requests passed, as did idempotency, executed staff/rollback scenarios, and sustained 100/250-user order tiers. Both closure race orderings preserved integrity; close-wins returned 404 although the API contract says 409. The 500-user sustained tier stopped during ramp at the host-memory guard. Final integrity passed and the original 695 historical orders/items retained their fingerprints.
- Recorded the closed-session 404 versus API-contract 409 discrepancy and resource-sampling limitations. Stage 11.2 remains incomplete; no Stage 11.3 work or optimization began. See `STAGE_11_2_REPORT.md`.

## 2026-12-02 ? Stage 11.1 performance baseline

- Resumed the prepared Locust baseline using the isolated WSL 2 Redis at `127.0.0.1:6381/0`; kept rate limiting enabled and left `.env` and the Memurai service unchanged. Reused `sqms_test_perf_20261202`.
- Four role smoke cases and 10/50/100-user runs completed with zero unexpected failures, zero observed 429s, and zero expected business conflicts. PostgreSQL integrity checks passed with zero duplicate tokens, duplicate idempotency keys, orphan items, or amount mismatches.
- Recorded measured throughput, latency, host/PostgreSQL samples, endpoint hot spots, limitations, and exported CSV/JSON locations in `STAGE_11_1_REPORT.md`. API-process resource sampling and exact steady-state timing remain limitations. Stage 11.2 was not started.

## 2026-12-02 — Hero preview motion

- Enhanced the product preview card with a slow floating 3D tilt and moving shadow, plus a synchronized glow behind it. The motion stays enabled at responsive widths and honors reduced-motion preferences.
- The homepage hero contract passed 23/23. Isolated Vite production build passed (112 modules; CSS 132.16 kB; JS 554.04 kB); existing >500 kB chunk warning remains. Output: `.build-check/homepage-preview-motion-20261202`.

## 2026-12-02 — Homepage grid and footer full-width correction

- Made the hero grid explicitly span the full hero stage and increased its line visibility while retaining the transition fade. Set the landing footer bar to full viewport width, with inner padding aligned to the page content width.
- The homepage contract passed 21/21. Isolated Vite production build passed (112 modules; CSS 131.77 kB; JS 554.04 kB); the existing >500 kB chunk warning remains. Output: `.build-check/homepage-fullscreen-footer-20261202`.

## 2026-12-02 — Homepage full-screen hero correction

- Made the hero and its content area at least `100vh`/`100svh`, keeping the first viewport dark and vertically centering the existing headline, actions and product preview. Moved the transition into a sibling region after the hero; its gradient ends at the active page background and uses 120px desktop, 100px tablet and 80px mobile heights. The grid fades independently, and the dark theme interpolates to its existing page background.
- Retained the How It Works reveal, aligned the following sections/footer to the same content width, set section/card spacing, and kept changes scoped to the landing experience.
- The homepage contract passed 19/19. Isolated Vite production build passed (112 modules; CSS 131.59 kB; JS 554.04 kB); the existing >500 kB JS chunk warning remains. Output: `.build-check/homepage-fullscreen-20261202`. Browser visual verification was not performed.

## 2026-12-02 — Homepage full-width hero transition

- Changed the public hero from a bounded card to an edge-to-edge dark section while keeping its content and product preview in a centered responsive grid. Removed its border, rounded corners and outer shadow. Added a 140px gradient into the active page background and faded the grid over the same interval; the destination color follows the existing light/dark background token.
- Reused the existing scroll reveal on How It Works, removed the duplicate bottom CTA, and set the homepage section spacing so the first section follows the hero fade directly. Footer and footer theme control remain.
- The focused homepage contract passed 14/14. Isolated Vite production build passed (112 modules; CSS 128.68 kB; JS 553.91 kB), with the existing >500 kB chunk warning. Output: `.build-check/homepage-hero-20261202`. No browser responsive verification was performed for this pass.

## 2026-12-02 — Landing page control and alignment correction

- Replaced the shared native theme dropdown with an accessible three-option Light/Dark/System segmented icon control, using inline SVG icons and the existing ThemeContext. The shared control remains in the existing public/auth and authenticated workspace headers; the headerless landing page places it in the footer.
- Removed the landing-only floating theme control and its absolute positioning. Aligned the landing footer to the hero’s inner content width, restored 24px top breathing room, tightened headline and preview styling, softened the preview elevation/rotation, and kept the responsive footer stacked on narrow screens. Authentication routes, theme persistence and system preference logic are unchanged.
- The focused theme/layout contract passed 20/20. Isolated Vite production build passed: 112 modules; CSS 129.58 kB, JS 554.48 kB. The existing >500 kB JS chunk warning remains. Build output is `.build-check/landing-refinement-20261202`.
- Brave rendered the light-theme landing page at a desktop viewport before the final footer-width adjustment. A later Computer Use observation returned the ChatGPT window instead of Brave, so the final responsive widths (360, 390, 768, 1024, 1440, 1920) and dark/system theme rendering remain unverified; no final screenshot is claimed.

## 2026-12-02 — Application spacing and palette consistency

- Root cause: the frontend package has no Tailwind dependency/configuration, so the Canteen Overview JSX's nested `grid`, breakpoint and gap utility classes emitted no CSS. The existing outer `portal-content` gap worked, but the nested metrics/resource rows did not. Added token-backed compatibility for the existing layout/color utility subset and explicit overview section/card grids; no dependency was added.
- Standardized requested light/dark palette and semantic colors in shared tokens, added the spacing scale, aligned operational preparation status with the shared information color, and set responsive overview grids (4/2/1 metrics, paired resource cards, stacked narrow layouts).
- Removed the duplicate Canteen Management topbar label and changed the sidebar toggle to a compact accessible icon while preserving its collapse behavior. Canteen selection and dashboard data/actions remain unchanged.
- Added a dependency-free overview layout contract (15 assertions). All 11 frontend utility/contract scripts passed (63 checks, 0 failures). Isolated Vite production build passed (112 modules; CSS 128.12 kB, JS 554.26 kB); the existing >500 kB JS chunk warning remains.
- Browser was available only in a signed-out state. Login/public rendering was accessible, but protected Canteen Admin layout and computed card gaps await manual QA sign-in; no portal screenshot or responsive admin result is claimed.

## 2026-12-02 — Application visual refinement

- Expanded the public landing page with an interactive customer/kitchen product preview, a clear order journey, workflow features, role-based workspace summaries, and refreshed calls to action. Preview data is explicitly labeled illustrative and does not call live services.
- Unified the public navigation, footer and authentication branding as Smart Queue; clarified workspace names and replaced remaining layout navigation glyphs with the shared inline SVG icon component. Updated page metadata. No backend behavior, API calls, dependencies or routes were changed.
- Applied the shared visual system to the live service-status page after browser inspection exposed unstyled controls, cramped diagnostics and merged metadata. Added responsive diagnostic cards, readable status states, a designed refresh button and accessible heading/status announcements.
- Inspected the rendered landing page and customer/kitchen preview, sign-in, registration, service status and not-found routes in Brave. Verified the registration and health pages in light/dark themes. Protected workspace screens were not browser-inspected in this pass because the browser session was signed out.
- All 10 frontend utility/contract scripts passed after the final source change (48 checks, 0 failures). Isolated Vite production build passed (112 modules; CSS 113.02 kB, JS 554.04 kB) with the existing >500 kB chunk warning. Output is isolated at `.tmp/ui-refinement-final-20261202`.

## 2026-12-01 — Canteen Admin visual polish

- Refined the canteen-admin shell with contextual Canteen Management branding, consistent inline SVG navigation and metric icons, a clearer active state, and improved compact/mobile layout. Updated overview, counters, staff assignments, categories, menu items, sessions and related dialogs using the existing theme tokens and styles; added restrained transitions, initials-based staff avatars, and menu image fallbacks.
- Removed pictographic emoji glyphs from frontend source and visible product acronym branding. Kept routes, requests, permissions, forms, session lifecycle and business behavior intact. Added no dependencies and made no backend changes.
- All 10 frontend utility/contract scripts passed (48 checks, 0 failures). The isolated production build passed (112 modules); Vite emitted its existing 500 kB chunk warning. Browser inspection confirmed the public/auth layout at localhost; protected admin pages and responsive admin views still need a signed-in manual browser review. The temporary loopback server was stopped.

## 2026-12-01 — UI Modernization Stage UI.3

- Applied a shared operations dashboard visual system to Staff Queue and Kitchen Orders, Canteen Admin overview/counters/staff/categories/menu/sessions, and all implemented Super Admin dashboard/canteen/administrator/user pages. Reused the UI.1 `DashboardShell`, `ThemeSwitcher`, semantic tokens, and the existing portal-specific selector and context wiring.
- Refined readable queue metrics and Serve Next control, status-filtered kitchen order cards, assignment and resource tables, metric cards, forms, status badges, empty/loading/error states, and confirmation overlays with responsive layouts. The existing paginated staff order filters remain the source of displayed status groups; no lane totals or additional APIs were introduced.
- Preserved all route paths, selector state, API calls, WebSocket hooks, order transition/confirmation handlers, database permissions and CASHIER read-only behavior. The theme now also toggles the conventional `dark` class for the existing service-session styling. No backend changes or dependencies were added.
- Five existing frontend management contract scripts passed: 7 assertions, 0 failures. Final production build `npm.cmd run build -- --outDir [local path omitted] --emptyOutDir` passed (111 modules; 543.08 kB JS chunk warning). No full backend regression was run.
- Browser checks were not available because the computer-use browser host was unavailable. Build output is isolated under `.tmp/sqms-ui3-build`.

## 2026-12-01 — UI Modernization Stage UI.2

- Rebuilt the public landing page with responsive branding, a locally drawn meal illustration, a three-step token workflow and customer calls to action. Added a responsive split authentication presentation with accessible password visibility controls and field-level required/password confirmation feedback; authentication payloads, redirects, registration rules and loading/error handling remain in the existing context and forms.
- Restyled the customer canteen discovery, counter/session details, menu, item details, cart/checkout, authoritative order confirmation, live tracking and order history. Preserved the existing API calls, cart scope checks, idempotency/retry and price reconfirmation logic, status values, pagination, and WebSocket hook. Canteens are labeled administratively active rather than currently accepting orders; counter/session availability stays distinct. Added lazy menu images and visible fallback illustrations.
- Reused UI.1 theme tokens, `DashboardShell`, account menu, theme control, and responsive navigation; customer desktop navigation now includes active-route indication and a cart count badge, with a mobile navigation drawer. No dependencies or backend changes were added.
- Ran the nine existing frontend utility/contract scripts once: 42 checks passed, 0 failed. Final production build `npm.cmd run build -- --outDir [local path omitted] --emptyOutDir` passed (110 modules; 542.33 kB JS chunk warning). Two fallback JSX fragment errors were caught by the build and corrected before the passing run.
- Browser acceptance (login, live customer flows, theme and mobile viewport) was not performed: the computer-use browser host was unavailable. No backend tests were run. Build output is isolated under `.tmp/sqms-ui2-build`.

## 2026-12-01 — UI Modernization Stage UI.1

- Added centralized light/dark/system theme preference with local persistence and a pre-paint theme initialization script. The shared semantic tokens also back the existing global CSS variables; added responsive dashboard shells with collapsible desktop navigation and a mobile drawer for customer, staff, canteen-admin and super-admin layouts, plus a refreshed public header/footer.
- Preserved route paths, authorization wrappers, existing Auth/Cart/Admin/Staff providers, canteen selector, logout destinations and nested `Outlet` rendering. Navigation was reconciled against current route definitions so unselected canteen admins see only a valid overview destination.
- Ran the nine existing frontend utility/contract scripts once: 42 checks passed, 0 failed. The sandboxed build attempts failed before Vite loaded because esbuild could not read a parent directory; the authorized command `npm.cmd run build -- --outDir [local path omitted] --emptyOutDir` then passed with 108 modules. Vite reported the existing large-chunk warning (535.17 kB). Output was written to isolated `.tmp/sqms-ui1-build`.
- Browser preview could not be opened because the computer-use browser host was unavailable. The temporary loopback Vite server was stopped. No backend tests or source behavior changes were made.

## 2026-12-01 — Stage 10.7 acceptance closure

- Verified the Super Admin dashboard refresh, QA canteen edit and active-session deactivation conflict, global user role/status controls, administrator assignment/revocation, and Customer denial of the Super Admin route in `sqms_test_qa_20261201`.
- Ran the focused account-status check across two separate Uvicorn workers using an ephemeral loopback Redis-protocol Pub/Sub listener. The status event reached the other worker, which closed the socket with 1008; the follow-up REST request returned 401.
- Updated the verification gates and milestone records. Milestone 10 development acceptance is complete. The broader optional Gate 16 suite was not repeated; G15 remains open, and G18/G19 production release blockers remain unchanged.
- No development database or installed Memurai service state was changed. No remote Git operation was performed.
- Milestone 11 still has no documented objective or stages; no M11 implementation began.

## 2026-12-01 — Milestone 10.1 approval reconciliation and Stage 10.2 dashboard

- Recorded the user's approved Stage 10 scope and G19 production deferral in `AGENTS.md`, `DECISIONS.md`, `MILESTONE_10.md`, and the Stage 10.1 audit. Committed documentation checkpoint `2d50bf3`.
- Replaced the static Super Admin overview with aggregate dashboard UI and added the Super Admin-only backend metrics endpoint, UTC order windows and non-payment order-value wording. No new dependency or schema migration was introduced.
- Targeted backend checks passed 7 assertions; the frontend dashboard contract check passed; Python compilation and `git diff --check` passed. The API contract now lists all 33 HTTP path templates.
- Browser acceptance could not run because the local Computer Use native pipe was unavailable. The targeted backend suite uses fake query results; live PostgreSQL metric reconciliation and browser interaction remain pending integration.
- Standard regression runner now contains 52 suites (46 backend, 6 frontend) and applies a 180-second timeout to each test process. The existing 50-suite, 1,233-check result remains historical and was not repeated at this stage.

## 2026-12-01 — Stage 10.3 canteen lifecycle

- Added global canteen search/status filters and a Super Admin canteen screen for create/edit/activate/deactivate. No permanent-delete route or control was added.
- Deactivation now conflicts while active sessions or outstanding orders exist. Canteen deactivation and service-session start serialize on the canteen row; the existing lifecycle suite now asserts a concurrent race outcome.
- Targeted fake-session lifecycle checks passed 3/3; the canteen frontend contract passed; Python compilation and whitespace checks passed. Live PostgreSQL/API and browser acceptance remain for the isolated Stage 10.7 checkpoint.
- Standard regression runner now contains 54 suites (47 backend, 7 frontend), with each child process limited to 180 seconds. The historical 50-suite run remains unchanged.

## 2026-12-01 — Stage 10.4 role governance and audit foundation

- Added recent-authenticated Super Admin role mutation, a PostgreSQL transaction advisory lock protecting the final active Super Admin, same-transaction audit records, and a read-only paginated audit endpoint.
- Added one-time operator bootstrap with explicit environment opt-in, interactive password entry, typed confirmation, and audit recording. No bootstrap action was run.
- Added cross-worker privilege-change WebSocket invalidation using the existing Redis Pub/Sub mechanism; REST and reconnect authorization remain database-backed.
- Targeted governance checks passed 6/6. Python compilation, 35-path OpenAPI inspection, Alembic offline SQL generation, and `git diff --check` passed. No live migration, existing database, or development service was changed.
- Standard regression runner now contains 55 suites (48 backend, 7 frontend); the historical 50-suite, 1,233-check pass remains unchanged.

## 2026-12-01 — Stage 10.5 canteen administrator assignment

- Added Super Admin canteen administrator listing, assignment, revocation and restoration using existing canteen-wide `MANAGER` assignments. Only active global `CANTEEN_ADMIN` accounts can hold an active assignment; no new schema or dependency was added.
- Added same-transaction audit records for assignment create/reactivate/update and used the existing cross-worker `assignment.revoked` event. The shared staff mutation routes now also enforce five-minute recent authentication for Super Admin actors, closing a bypass around the dedicated assignment endpoints.
- Added a paginated frontend workflow and route. Targeted backend checks passed 4/4, including fresh/stale/mismatched authentication, assignment audit, revocation publication and target-role validation. The frontend assignment contract passed. Python compilation passed; `app.openapi()` exposes 37 paths and `docs/API_CONTRACT.md` now records them.
- Browser acceptance and live PostgreSQL/Redis integration checks were not run; they remain for Stage 10.7. The current runner contains 57 suites (49 backend, 8 frontend); no full regression or build was repeated at this stage.

## 2026-12-01 — Stage 10.6 global user management

- Added a Super Admin-only paginated directory with name/email search, global role and active-status filters, and a minimal response schema that excludes credentials, password hashes, tokens and phone fields.
- Added audited role and account-status controls with recent authentication. Role changes and status changes share the PostgreSQL governance advisory lock; concurrent attempts cannot demote or deactivate the final active Super Admin. Status and role changes publish the existing cross-worker privilege-change event.
- Added the global user management interface with accessible filtering, confirmation prompts, pagination and visible error/success states. No deletion or impersonation path was added.
- Targeted governance checks passed 3/3; the frontend user-management contract passed; Python compilation and 39-path OpenAPI inspection passed. No live database or browser was used.
- The standard runner now contains 59 suites (50 backend, 9 frontend); full regression and production build remain for Stage 10.7.

## 2026-12-01 — Stage 10.7 integration checkpoint

- Final isolated standard regression passed 59/59 suites and 1,277 checks, with zero failures, in 236.3 seconds. The isolated test database was upgraded through the privileged audit migration; the development database was not accessed.
- Production build passed in an isolated temp directory (104 modules). The minified JS bundle is 539.11 kB and retains Vite's >500 kB chunk warning.
- Corrected a missing dashboard import and duplicate frontend service export found by the suite. Reconciled old canteen lifecycle assertions with the approved conflict-on-active-work rule and made isolated audit-test cleanup remove only its own synthetic actor records.
- Existing Gate 16 19/19 live Redis evidence, G18 outage evidence, G15 disposition and pre-M10 user-performed browser acceptance are preserved. A new cross-worker account-status socket assertion was added to the optional harness but could not be run because temporary Memurai did not bind the isolated port. The existing service remains stopped and unchanged.
- Stage 10 browser acceptance remains pending because the native browser-control pipe is unavailable. G19 target-specific deployment checks and workload-based capacity validation remain deferred to production release. Stage 10.7 is recorded as partial; no Milestone 11 work began.

## 2026-12-01 — Stage 10.7 continuation attempt

- Tried to resume Super Admin browser acceptance and the new live account-status cross-worker WebSocket assertion from checkpoint `b7d8a33`.
- The native computer-use controller worked, but Brave was on a new-tab page. The isolated QA database connection timed out; no SQL query or mutation completed and the development database was not accessed.
- No Redis-compatible listener or task API/frontend was available on the probed ports. The installed Redis/Memurai service-state query was unavailable, and no service state was changed.
- Both acceptance checks remain unverified. Updated `STAGE_10_7_REPORT.md`, `VERIFICATION_GATES.md`, `PROGRESS.md`, and `ROADMAP.md` with the evidence and exact blockers. Milestone 11 did not start.

## 2026-12-01 — Stage 10.1 audit prepared for review

- Prepared `STAGE_10_1_AUDIT.md` from the existing Super Admin frontend shell, backend routes/security dependencies, models/migrations, API contract and reusable service/UI patterns. The audit found no Super Admin global user-management API and no persisted audit-log model in the inspected backend paths.
- No application source, API behavior, schema, or dependencies changed; no tests were needed for this read-only audit.
- Stage 10.1 awaits user review/approval of product and API scope. Stage 10.2+ implementation has not started. The G19 production gate conflict recorded in the audit must be resolved before Stage 10.7.

## 2026-12-01 — User-performed browser acceptance

- The user reported 26/26 isolated manual browser checks passed: customer workflow 3/3, price reconfirmation 6/6, staff workflow 6/6, administrator CRUD 7/7, and authorization/resource isolation 4/4. These are recorded as user-performed results; the agent could not independently capture the browser session.
- G04, G06 and G11 are reconciled to PASS for the reported acceptance scope. The user approved G15's indeterminate-impact disposition for Milestone 10 entry; its underlying incident remains open and all potentially affected records remain preserved.
- The isolated QA database and its acceptance records are retained. No existing database was cleaned or modified as part of this closure. G19 remains blocked and deferred to production release; Milestone 10 has not started.

## 2026-12-01 — Approved pre-Milestone 10 policy remediation and final verification

- Updated `AGENTS.md` with task-scoped inspection, reuse of verified evidence, targeted-test/full-suite selection, bounded command timeouts, and concise checkpoint reporting while preserving all security and acceptance gates.
- Implemented approved G09 checkout price confirmation/conflict and item/category availability behavior with ordered catalog locks; implemented G10 post-commit assignment socket invalidation and staff event scope revalidation; implemented G18 shared Redis sliding-window limits and fail-closed responses. See source, tests, `DECISIONS.md` and `docs/API_CONTRACT.md`.
- Added 7 deterministic G18 tests and included the new price-confirmation regression, bringing the standard suite to 50 cases. Strengthened the runner to require a `sqms_test_*` database and explicit non-default loopback API target.
- At that checkpoint, full regression was **47/50 suites; 1,207 passed and 12 failed checks; exit 1** because the three event suites needed live Redis Pub/Sub. This was superseded by the 2026-12-01 isolated Redis and full-regression verification below; no assertions were removed or waived.
- Production build succeeded with 100 modules and the known large-chunk warning (516.95 kB minified JS).
- Browser control host was unavailable, so there is no current CRUD submission or post-G09 browser evidence. The current extended Gate 16 harness was skipped by user instruction; previous Gate 16 evidence remains historical.
- Safety finding: an earlier regression request reached a pre-existing API at `127.0.0.1:8000`; its database is unknown and may have been affected. No cleanup or further request was made. Current runner and full run used only an isolated test DB/API.
- Readiness remains **NOT READY**; no Milestone 10 feature work started.
- Reviewed local closure committed as `4e1d484`; no remote Git operations were performed.

## 2026-11-30 — Final approved pre-Milestone 10 verification update

- Fixed Admin Menu Management to use `canteenService.listCounters`; added a dependency-free service contract regression.
- Updated Order Tracking to search all paginated canteens/counters and list active sessions through the 200-response sessions endpoint. Added seven regression checks. Browser retest found the correct acceptance canteen/session, showed current token #1 and one waiting order, and removed the repeated no-active-session 404 console errors.
- Reconciled all 31 HTTP OpenAPI path templates in `docs/API_CONTRACT.md`; corrected the counter queue route, candidate query parameter, paginated category response, WebSocket ticket route, and staff `/orders` route.
- Full isolated regression passed 48/48 suites, 1,212 checks, 0 failures, exit 0 in 97.0 seconds. Production build passed (100 modules); 516.14 kB minified JavaScript chunk warning remains.
- Gate 16 live two-worker assertions passed using isolated DB `sqms_test_codex_20261130` and persistence-disabled loopback Memurai on port 16437, Redis DB14. The pre-existing Memurai service and its files were not changed.
- Browser verification covered responsive customer checkout/confirmation/tracking/cancel, staff queue/fulfillment, admin overview/management screens, authorization routes, WebSocket connection, and clean console after reload. Gate 11 remains partial for browser expiry and admin CRUD submission.
- Readiness remains **NOT READY**. Menu/order race, live assignment revocation policy, rate-limit policy, and production deployment settings remain open. Milestone 10 has not started.

## 2026-11-30 - Approved pre-Milestone 10 remediation

- Fixed order confirmation unit/line amounts to read `unit_price` and `subtotal`; added five frontend regression assertions and included them in the standard suite.
- Added serialized `is_replayed` response metadata and schema regression checks; reconciled order API paths, fields, statuses and idempotency headers.
- Replaced the Gate 16 false-positive stub with guarded two-worker WebSocket/Pub/Sub checks. It refuses a non-test DB, default Redis port, Redis DB 0, or non-loopback endpoint and does not drop schemas. Live checks remain blocked because no isolated Redis listener was available.
- Final full regression: 46/46 suites, 1,202 checks passed, 0 failed. Production build passed (100 modules); 515.35 kB chunk warning remains.
- Gate 11 post-fix browser verification was not completed because the browser-control host was unavailable. Readiness remains NOT READY; Milestone 10 has not started.

## 2026-11-30 — Pre-Milestone 10 verification closure

- Initialized a local Git repository and established a reviewed baseline checkpoint. No remote was created. Secrets, local environment files, virtual environments, dependencies, generated output, logs, and local DB artifacts are excluded by ignore rules.
- Created isolated PostgreSQL database `sqms_test_codex_20261130`, applied the existing Alembic migrations, and used a separate local API/frontend runtime. The development database `sqms_db` was not modified.
- Full default regression passed: 45/45 suites, 1,196 checks passed, 0 failed, exit 0. First attempt had one CP1252 output-encoding failure; the rerun used process-scoped UTF-8 settings and passed.
- Frontend pagination utility passed 19/19 checks. Production build passed (99 modules) with the known 515.22 kB chunk warning.
- Browser acceptance verified customer login/logout, protected-route redirect, canteen/counter/menu browse, cart addition, order submission and queue token allocation. Found confirmation line unit/subtotal values render as `NaN` while total is ₹25.00. No application source was changed.
- Gate 11 remains PARTIAL. Gate 16 remains BLOCKED because no local Redis service or Docker was available; the optional multi-process suite was not run.
- Updated the project context, roadmap, progress, decisions, gate register, and pre-M10 report with current results and pending requirements.

## Earlier history

The earlier handover/audit is recorded in ROADMAP.md. Reported historical suite totals remain unverified because supporting logs/commands were not recovered.

## 2026-12-01 - Targeted pre-Milestone 10 verification closure

- Corrected Gate 16 harness fixtures so shared-read quotas use a dedicated active customer and Retry-After checks handle case-insensitive response headers. No application source changed.
- Gate 16 current two-worker live verification passed 19 assertions on isolated, persistence-disabled loopback Memurai.
- Final standard regression passed 50/50 suites and 1,233 checks with UTF-8 process output.
- Recorded remaining G06/G11 browser, G15 read-only incident review, G09 concurrency, G18 workload and G19 deployment prerequisites. Milestone 10 remains unstarted.

## 2026-12-01 - UI Modernization UI.4 verification closure

- Completed the final available visual review with the existing Brave session. Inspected the sign-in page at responsive widths 360, 390, 768, 1024 and 1440 px, the landing page at 390 and 1440 px, and registration at the current native viewport. No horizontal page overflow was visible in the inspected views; narrow pages scroll vertically. Observed light, dark and system theme selection, and theme persistence while navigating to sign-in. Screenshots were captured in the task session; no image artifacts were saved.
- Browser accessibility evidence included the skip-to-content link, semantic headings, labeled email/password fields and an accessible password visibility control. No formal WCAG conformance claim is made. Authenticated customer/staff/Canteen Admin/Super Admin workflows remain unverified in this stage because no isolated QA database/API target or QA credentials were configured.
- All 9 frontend regression scripts passed: 42 checks, 0 failures. The consolidated backend regression was attempted once and stopped safely before running suites (exit 1) because no `sqms_test_*` `DATABASE_URL` was configured; no development database was accessed.
- Final isolated production build passed (Vite 6.4.6; 111 modules; 1.97 s). CSS: 85.62 kB raw / 14.47 kB gzip. JavaScript: 543.08 kB raw / 136.65 kB gzip. The known >500 kB JS chunk warning remains. JS size matches the recorded UI.3 build baseline (543.08 kB).
- No UI.4 application-source correction was justified by the available evidence. JavaScript-only compliance remains intact (0 frontend `.ts`/`.tsx` files); package dependencies remain React, React DOM and React Router, with no Redux or Axios added. Full authenticated browser acceptance and the consolidated backend regression remain partial pending an isolated QA runtime and credentials.

### 2026-12-11 — Monitoring Stage 12.2 verification follow-up

- Corrected the runtime rule-health check for Prometheus v3, the Grafana default dashboard file path, and memory-watcher cleanup error handling. PowerShell parsing passed for all three monitoring scripts; `git diff --check` passed.
- The isolated Stage 12.2 backend and Redis DB 12 became ready, but available physical memory fell to 1.919 GiB. The required guard stopped further verification. Owned processes were shut down; unrelated listeners and Memurai were preserved. Stage 12.2 remains unaccepted pending a safe full runtime and five-dashboard visual review.

### 2026-12-11 — Defer Stage 12.2 runtime acceptance

- Recorded the owner decision: Stage 12.2 is **Deferred — runtime verification pending due to environment limitations**, not passed or accepted. Its Prometheus/Grafana implementation and historical evidence remain preserved, and the protected report hash is unchanged.
- Updated the roadmap dependency: Prometheus/Grafana runtime is required only for monitoring-runtime/deployment acceptance, not normal SQMS development or independent core application work. No Stage 12.3 or Milestone 13 was added.
- Roadmap review records completed application capabilities, remaining verification and production gates, the accepted Stage 11.5 data incident/performance limits, and the fact that no next core feature stage is currently specified. No application code or UI was changed.

### 2026-12-11 — Isolated application regression

- Created and migrated `sqms_test_full_regression_20261211_01`; verified the live API against this database and isolated Redis DB 15. The API was stopped after tests; PostgreSQL and Memurai services were preserved.
- Executed all 50 backend suites: 45 passed and 5 were blocked at import time by absent `fakeredis`/`websockets` test dependencies; no application assertion failures. Eight standalone Stage 12.1 metrics-security checks passed. Existing frontend/build/diff-check evidence was reused, not repeated.
- Detailed outcomes are in `artifacts/application-regression/full_regression_20261211.json` and `backend-batch-20261211.log`. No application code or accepted UI changed.


### 2026-12-11 isolated regression completion

- Installed test-only `fakeredis==2.41.0` and `websockets==13.1` in `backend/.venv`, recorded them in `backend/requirements-test.txt`, and confirmed `pip check` passes. Runtime `requirements.txt` and runtime dependencies were not changed for these test packages.
- Resumed the five suites previously blocked before assertions. All passed: Redis broadcast (25 checks), Redis reliability (26), Stage 9.9 gap closure (67), Stage 9.10.4 staff permission lifecycle (44), and Stage 9.10.7 WebSocket security (16). With the prior 45 passing suites still applicable and no application source changes, the consolidated result is **50/50 suites passed, 1,238 pass markers, zero assertion failures, zero blocked suites**.
- Made only test-harness safety corrections to the Stage 12.1 observability and multiprocess scripts: explicit unprotected disposable database selection, protected database/prefix rejection, loopback isolated Redis DB selection, configurable non-default loopback ports, actual `current_database()` verification, and exact database-baseline restoration for the observability fixture. Existing assertions were retained.
- Stage 12.1 observability verification passed; it restored every tracked table count to its pre-run baseline, verified metrics scraping did not mutate database counts, and reported zero checked-out DB connections after WebSocket checks. The two-process smoke passed on ports 18120/18121 with process-local counters 1/0; both child processes stopped and both ports closed.
- The isolated PostgreSQL database remains retained temporarily and contains synthetic regression records only. Read-only referential-integrity checks found zero orphans. Memurai DB 0 and PostgreSQL services were preserved; test Redis used DB 15, which ended at zero keys after one short-lived test ticket expired naturally. No Prometheus/Grafana started.
- `py_compile`, `pip check`, and `git diff --check` passed. Prior frontend 13/13 scripts and production build (Vite 6.4.6, 116 modules) were reused because no frontend code changed. Browser automation was not run; no browser acceptance is claimed here. Manual smoke checklist: public `/`, `/login`, `/register`; Super Admin dashboard/users/canteens/assignments; Canteen Admin overview, counters, staff, categories, menu and sessions; Staff queue/orders and status progression; Customer canteen/menu/cart/checkout/order confirmation/tracking/cancellation; verify role isolation, light/dark themes and narrow viewport layout.
- Evidence: `artifacts/application-regression/full_regression_20261211.json`, `artifacts/application-regression/backend-batch-20261211.log`, `artifacts/application-regression/backend-resume-20261211.log`, and `artifacts/application-regression/stage12_1_expanded_20261211.json`. Stage 12.2 remains deferred and unaccepted; the protected `STAGE_12_2_REPORT.md` hash is unchanged. No Stage 12.3 or Milestone 13 work began.


## 2026-12-11 - Final application acceptance and development closure

- The owner reports completing manual browser acceptance: **38/38 checks passed, 0 failed, 0 pending** across public/authentication (5), Super Admin (5), Canteen Admin (6), Customer (8), Staff (7), and live workflow/theme/responsive/access checks (7). Classified as owner-reported manual browser acceptance, not automated testing.
- Consolidated the current evidence: backend 50/50 suites and 1,238 pass markers, zero failures/blocked; frontend 13/13 scripts; production build; Stage 12.1 expanded observability/multiprocess checks; zero orphan-reference checks. Prior successful automated checks were not repeated. No accepted UI source was changed.
- Recorded and corrected the temporary QA setup incident: the seed process imported application settings before applying the disposable `DATABASE_URL`, briefly targeting `sqms_local`. Only the exact synthetic fixture (4 users, 1 canteen, 2 counters, 2 categories, 2 items, 2 assignments, 1 session; no orders/audits) was removed transactionally after identity verification. A read-only follow-up found none of those fixture rows. Corrected test helpers now require explicit unprotected disposable PostgreSQL and isolated Redis targets, verify the effective DB before mutation, set process overrides before app imports, and fail closed. The focused safety tests passed 6/6.
- Temporary credentials remain in ignored `.tmp/` and were not added to tracked files. Task-owned API/Vite services were stopped and ports 18119/3002 verified closed; the pre-existing port 3000 listener remained open. PostgreSQL and Memurai were preserved; the disposable manual QA database remains temporarily retained.
- Functional development and UI acceptance are closed within the tested scope. Production readiness is not claimed: G18 retains development-only pass evidence and needs workload-capacity validation; G19 remains BLOCKED pending a chosen target and its target-specific checks. The historical Stage 11.5 order-fingerprint mismatch remains unresolved and preserved.
- Stage 12.2 remains deferred and unaccepted; protected report SHA-256 is unchanged. No Stage 12.3, Milestone 13, deployment or infrastructure purchase was started. See `APPLICATION_ACCEPTANCE_REPORT.md` and `artifacts/application-regression/manual_qa_setup_incident_20261211.json`.
