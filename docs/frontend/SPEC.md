# R Matrix frontend: build specification

Owner: Rahil Wankhede
Repository: C:\dev\r-matrix (work on branch `frontend`)
Spec version 1.0, December 2026
Save location in the repo: `docs/frontend/SPEC.md`

---

## 0. Operating rules (read first, they apply to every stage)

1. Scope: you build the frontend, plus one small, clearly gated backend change (Stage A). All other backend behaviour stays as it is. If you think another backend change is needed, stop, describe it, and wait. Do not make it.
2. Truth over theatre. Never use mock data, fake progress, fake statuses or invented numbers. A control exists only if a real endpoint backs it; otherwise leave it out or disable it with a one-line reason. If the backend is unreachable, show an honest error state.
3. Status words, and only these: VERIFIED | IMPLEMENTED | BLOCKED | INCOMPLETE | FAILED. VERIFIED means you ran something and saw the result (command output, an end-to-end test, a measurement). Typecheck, lint and build passing do not verify behaviour.
4. Secrets: never print values from `.env` files, tokens, cookies or passwords. Report only "set" or "not set". Every backend test run must set `TELEGRAM_BOT_TOKEN=""`, `TELEGRAM_OWNER_CHAT_ID=""`, `TELEGRAM_OWNER_USER_ID=""` so no real Telegram message is ever sent.
5. Windows: do not change Smart App Control or any security setting, do not install system software. If a native package is blocked, copy the exact error, name the package, and use the fallback ladder (WASM or pure-JS alternative). Report it.
6. Do not reuse anything from the old frontend clone (the folder under `...\R matrix ai\...`): no code, images, text or assets. This is a fresh build.
7. Privacy in the browser: never store answers, document text, chat messages, memory items or search queries in localStorage, sessionStorage, IndexedDB or cookies. Keep them in memory only (React and TanStack Query cache). The only persisted UI state allowed is the sessionStorage key `rm.boot.seen`.
8. Git: create branch `frontend` from `main`. Make one local commit per finished stage, message `Frontend stage X: <summary>`, only after that stage's checks pass. Never push, never commit to `main`, never commit `.env*`, `node_modules`, `.next`, test results, or screenshots that contain real data. Work only in `C:\dev\r-matrix`.
9. Progress file: maintain `docs/frontend/PROGRESS.md` with one line per stage (status, date, commit hash, notes, open issues). Update it after every stage. In a new session: read this spec and PROGRESS.md, then continue at the first unfinished stage. Do not redo finished stages.
10. Checkpoint: after Stage C (Documents) stop, send the report with screenshots, and wait for me to say "continue". Between other stages, keep going without asking unless blocked.
11. Contract: the backend OpenAPI file (`backend/openapi.json`, produced in Stage A) is the source of truth for request and response shapes. Where this spec and the OpenAPI file disagree, the OpenAPI file wins. List every discrepancy in the report.
12. Quality floor for every screen: works from 360 px to 1440 px wide, keyboard reachable with a visible focus ring, respects `prefers-reduced-motion`, contrast at least 4.5:1 for text, meaning never carried by colour alone, no raw JSON or stack traces shown to the user.

---

## 1. Scope

Build: Landing experience (scroll story), Documents (the main screen), Chat, Memory, Work (projects and tasks), Dashboard, Status.

Do not build: login or sign-in screens (see section 12), a Research page, an Agents page, settings editing, a dark-mode toggle, deployment files, Docker.

Auth seam: all authentication goes through one provider (`SessionProvider`, `useSession()`). For now it uses the dev session described in Stage A. Login will be added later by replacing that one provider, without touching pages.

Theme: light only for v1 (name the CSS tokens so a dark theme can be added later).

---

## 2. Backend facts you must respect

Run locally. API base `http://localhost:8000`. Frontend origin `http://localhost:3000`. Always use the hostname `localhost` for both (never `127.0.0.1`): the session cookie is host-scoped and `ALLOWED_ORIGINS` is `http://localhost:3000`. All fetches use `credentials: "include"`.

Auth and CSRF:
- Session cookie `r_matrix_session` (HttpOnly, SameSite=Lax) is set by the API.
- `GET /api/v1/auth/session` returns `{valid, owner_id, expires_at, csrf_token}` when valid.
- Every POST, PATCH, PUT and DELETE must send header `X-CSRF-Token: <csrf_token>`. Keep the token in memory only. On 401 or `csrf_failed`, re-establish the session once and retry once, then show the error.

Errors: every error body is `{"error": {"code", "message", "correlation_id"}}`, including 422, 429 and 503. Show `message`; show `correlation_id` as a small copyable "Reference". 503 from chat means the local model is busy or starting.

Dates: timestamps are UTC. Some endpoints return them with a `Z`, some without (for example `2026-12-15T09:00:00`). Rule: a timestamp with no timezone designator is UTC. Display everything in Asia/Kolkata using `Intl.DateTimeFormat("en-IN", { timeZone: "Asia/Kolkata", ... })`. Work endpoints also return ready-made `*_ist` strings; prefer them there. When sending a due or reminder time, send the IST string `"YYYY-MM-DD HH:MM"`.

Lists return plain arrays (no totals). Paginate with `limit` and `offset`; there is another page when the returned length equals `limit`.

Endpoints you will use (confirm exact shapes in `openapi.json`):

| Area | Endpoints |
|---|---|
| Health | `GET /health`, `GET /api/v1/health` (database, ollama, research, dev_auto_session) |
| Session | `GET /api/v1/auth/session`, `POST /api/v1/dev/session` (Stage A) |
| Documents | `GET /api/v1/documents`, `POST /api/v1/documents/upload` (multipart `file`, optional `display_name`; returns 202 with status `processing`), `GET /api/v1/documents/{id}`, `GET /{id}/chunks?page=`, `GET /{id}/pages`, `POST /{id}/retry`, `DELETE /{id}` (permanent), `POST /bulk-delete {ids}`, `POST /search {query, document_id?, limit}`, `POST /ask {question, document_ids?, limit}`, `POST /reindex`, `POST /{id}/suggest-memory` |
| Chat | `POST /api/v1/conversations`, `GET /api/v1/conversations`, `GET /{id}`, `DELETE /{id}?permanent=true`, `POST /bulk-delete {ids}`, `GET /{id}/messages`, `POST /{id}/chat {message, model?, stream}` |
| Memory | `GET /api/v1/memory?category=&approval_state=`, `GET /pending`, `GET /search?q=`, `POST`, `PATCH /{id}/approve`, `PATCH /{id}/reject`, `PATCH /{id}` (approved only), `DELETE /{id}` |
| Work | `/api/v1/projects` (POST, GET, GET {id}, PATCH, DELETE = archive), `/api/v1/tasks` (POST, GET, `GET /due-soon?within_hours=`, GET/PATCH/DELETE {id}, `POST /{id}/complete`, `GET /{id}/history`) |
| Status | `GET /api/v1/system/storage`, `POST /api/v1/system/compact`, `GET /api/v1/jobs`, `POST /api/v1/documents/reindex` |
| Dashboard extra | `POST /api/v1/agents/daily_summary/run {"input": {}}` then `GET /api/v1/agents/runs/{id}` (one on-demand button only) |

Chat streaming format (Server-Sent Events over `fetch`): events are separated by a blank line; each event has one or more `data:` lines which you join with `\n`; the stream ends with `data: [DONE]`; a failure arrives as `data: [ERROR: <message>]`. Implement a real parser (not `split("\n")`), with unit tests.

Allowed values: priority `low|medium|high|critical`; project status `active|paused|completed|archived`; task status `pending|in_progress|completed|cancelled`; memory category `profile|project|preference|fact|temporary`.

---

## 3. Stack and layout

Pinned versions (proven in the Stage 0 probe on this machine; pin exactly, commit the lockfile):
next 16.5.1, react and react-dom 19.3.1, tailwindcss 4.3.3, motion ^15, @tanstack/react-query ^5, playwright-core ^1.66 with the system Edge.

Also use: @tanstack/react-virtual, lucide-react (import icons individually), react-markdown + remark-gfm (dynamic import only, no raw HTML plugin), vitest, openapi-typescript (dev), @axe-core/playwright (dev). No other runtime dependencies without a written reason in PROGRESS.md.

```
frontend/
  src/app/            routes: / (landing), (app)/documents|chat|dashboard|memory|work|status
  src/components/     ui/ (primitives), shell/, documents/, chat/, memory/, work/, landing/
  src/lib/            api/, session/, query/, sse.ts, time.ts, format.ts, upload.ts
  src/content/        landing.ts (all landing copy and facts)
  e2e/                playwright tests and support (backend harness)
  public/
docs/frontend/        SPEC.md, PROGRESS.md, LOGIN_LATER.md, screenshots/
```

Ports: dev uses 3000 (web) and 8000 (API). End-to-end tests use 3100 (web) and 8100 (API) with a temporary database, so they never touch real data.

---

## 4. Stage A: backend dev session and OpenAPI export

Why: every backend route requires a login session, and there is no login screen yet. A frontend with no session would show nothing. We keep all real security code in place and add one dev-only way to obtain a session. It is deleted when the login screen ships.

A1. Preconditions (stop and report if any fails): `git status` clean on `main`; the backend suite passes; M9.7 is applied, meaning (a) a CSRF 403 for an allowed origin carries `Access-Control-Allow-Origin`, and (b) document upload returns 202 and processes in the background. A real owner account exists in the database (check read-only; if not, tell me to create it with `scripts/bootstrap_owner.py` using shell variables, and never ask me to paste the password anywhere).

A2. Create branch `frontend`.

A3. Config: add `dev_auto_session: bool = False` (`DEV_AUTO_SESSION`). Add it to `.env.example` as `DEV_AUTO_SESSION=false` with the comment "Local frontend development only. Skips login. Refused unless APP_ENV=development and APP_HOST is loopback. DELETE when the login screen ships."

A4. Gating (all three must hold or the app refuses to start): flag is true, `APP_ENV == "development"`, `APP_HOST` is one of `127.0.0.1`, `localhost`, `::1`. When the flag is true and valid, log one loud WARNING at startup. When the flag is false, the route must not exist at all (404).

A5. Endpoint `POST /api/v1/dev/session`: finds the single owner; if none, 409 with code `owner_missing` and message "No owner account exists. Create one with scripts/bootstrap_owner.py." Otherwise creates a real session row (12 hours), sets the same cookie with the same flags as normal login, and returns `{"authenticated": true, "expires_at": "...", "csrf_token": "...", "dev_session": true}`. The CSRF middleware must treat it like login: Origin is checked, no token required. Apply the login rate limiter. Write an audit event (actor `dev`, action `dev_session_created`). Do not modify `require_auth` or any existing auth code path.

A6. Add `"dev_auto_session": <bool>` to `GET /api/v1/health`.

A7. Tests (new file): flag off gives 404; flag on in development works and the cookie then passes `GET /auth/session`; CSRF still enforced on a write made with that session; evil Origin gets 403 with a readable CORS-headed error; production plus flag refuses to start; non-loopback host plus flag refuses to start; no owner gives 409; audit event written; rate limit applies; health shows the flag. Run the full backend suite (Telegram empty). All earlier tests must still pass.

A8. Add `scripts/export_openapi.py` that writes `backend/openapi.json` deterministically from the app object (no server needed). Commit the generated file.

A9. Update `docs/operations/KNOWN_LIMITATIONS.md` with a section "Dev auto-session (temporary, remove when login ships)".

Acceptance: backend suite green, new tests green, `openapi.json` present. Commit `Frontend stage A`.

---

## 5. Design system

Feel: a quiet, warm, architectural interior at golden hour. Premium means restraint: generous space, few elements, careful type. The app is calmer than the landing page. Spend boldness in one place (the landing page threads and the arch doorway).

Colour tokens (CSS custom properties; Tailwind `@theme`):

| Token | Hex | Role |
|---|---|---|
| `--linen` | `#E7E0CB` | page background |
| `--bone` | `#F1ECDC` | inputs and raised panels, used sparingly |
| `--walnut` | `#2A1E17` | text; dark ending of the landing page |
| `--clay` | `#7A351D` | primary buttons, links, active marks |
| `--sage` | `#6F7552` | ready and selected states (fill only) |
| `--amber` | `#C79A58` | light, glows, focus ring on dark (fill only) |

Derived: `--line` walnut at 14% alpha (borders and dividers); `--muted` walnut at about 68% alpha (secondary text, must reach 4.5:1 on linen; adjust the alpha if it does not). Sage and amber are never used for small text. Verify every text pair with a contrast calculation and put the results in PROGRESS.md.

Hard visual rules: no CSS gradients anywhere (flat colour and alpha only); no blue or purple; no shadows except one soft shadow on dialogs and drawers; panels are defined by a 1px `--line` border or by whitespace, not by cards with shadows.

Type (self-hosted through `next/font/google`, which downloads at build time; confirm the built output has zero `googleapis.com` or `gstatic.com` URLs):
- Display: Instrument Serif, regular and italic only.
- Body and UI: Hanken Grotesk, weights 400 and 600 only.
- Scale: display `clamp(2.75rem, 7vw, 6.5rem)` line-height 0.95; page title 2.25rem serif; section title 1.5rem serif; body 1rem/1.6; small 0.875rem. Line length at most 68ch. Tabular numerals in tables.
- Sentence case everywhere. Navigation items and page titles in Title Case. No all-caps labels (acronyms like PDF, OCR, IST are fine). No eyebrow labels above headings. No numbered markers. No middle-dot strings. No trailing arrows on buttons. Never emphasise a single word of a headline with italic or colour.

Shape: control radius 10px, panel radius 14px. The arch (`border-radius: 999px 999px 0 0`) appears only on the landing page: the Enter doorway and the illustration frames.

Motion tokens: 100, 150, 200, 300 ms only inside the app. Ease-out on enter, ease-in on exit. Animate `transform` and `opacity` only. No bounce or elastic. No infinite loops except skeleton shimmer and spinners. The landing page has its own documented exceptions (section 8). Always honour `prefers-reduced-motion`.

Primitives to build (accessible, tested): Button (primary, secondary, quiet; loading keeps its width), IconButton (requires `aria-label`, tooltip), TextInput, Textarea, Select, Checkbox, Chip, Tabs, Dialog and ConfirmDialog (native `<dialog>`), Drawer, Toast (aria-live polite, own implementation), Skeleton, EmptyState, ErrorState, Spinner, SelectionBar, Kbd.

Focus ring: 2px `--clay` with 2px offset on light surfaces, `--amber` on dark.

---

## 6. App shell and global behaviour

Shell: left rail on desktop (wordmark "R Matrix" in Instrument Serif, then Documents, Chat, Dashboard, Memory, Work, Status). Documents is the home screen after entering (`/documents`). On phones the rail becomes a bottom tab bar with the same six items (icon plus label). No "Sign in" or "Sign out" anywhere for now.

Each route has its own `loading.tsx` skeleton, a page `<title>`, and moves focus to the page `h1` after navigation.

Data layer:
- One typed API client built on `fetch`, using types generated from `backend/openapi.json` (`npm run api:types`). Default timeout 30 s via `AbortSignal.timeout`. Maps the error envelope to a typed `ApiError`.
- TanStack Query: `staleTime` 30 s, `retry` once for network errors on GET only, never retry mutations, `refetchOnWindowFocus` only for Dashboard and Status. A central query-key factory.
- Uploads use `XMLHttpRequest` for progress (with CSRF header and `withCredentials`). Chat streaming uses `fetch` with a `ReadableStream` and an `AbortController`.
- Prevent duplicate calls: query de-duplication, disable submit buttons while pending, and never fire a POST from an effect (React Strict Mode runs effects twice in development; the dev-session call must be guarded by a single shared promise).
- Run independent requests in parallel (Dashboard and Status load their sections as separate queries, never in a waterfall).
- Optimistic updates with rollback and an error toast for: deleting documents, chats, memory and tasks; completing a task; approving or rejecting memory; sending a chat message.
- Debounce search and filter inputs by 300 ms. Paginate lists (page size 50, "Show more"). Virtualise a list only when it holds more than 100 rows.

States on every screen: loading (skeleton shown only if the wait exceeds 150 ms, shaped like the final content, previous data kept during refetch), empty (what this is and the one action to fill it), error (plain message, "Try again", copyable reference), and offline backend ("Can't reach the R Matrix server at localhost:8000. Check that it's running." with Retry).

Writing rules for all interface text: plain verbs, sentence case, active voice, buttons say what they do ("Delete 3 documents", not "OK"), the same action keeps the same name through confirm, toast and result ("Delete" then "Deleted"), errors say what happened and what to do and never blame the person. Use "Delete" only for permanent deletion.

Security for the web app: no `dangerouslySetInnerHTML`; render markdown without raw HTML and open links with `rel="noopener noreferrer"` for `http` and `https` only; send a production Content-Security-Policy (`default-src 'self'`, `connect-src 'self' http://localhost:8000`, `img-src 'self' data: blob:`, `style-src 'self' 'unsafe-inline'`, `script-src 'self' 'unsafe-inline'`, `frame-ancestors 'none'`), plus `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`. Development may relax script rules for React's dev tooling only. No third-party scripts, no analytics, no remote fonts or images.

Performance rules: route-level code splitting (default), dynamic import for the markdown renderer, document viewer drawer and virtualised lists, `LazyMotion` with `domAnimation` for `motion`, `next/image` for all raster images with `images.formats: ["image/avif", "image/webp"]` (AVIF is off by default; this line is required), lazy-load images below the fold, `priority` only for a genuine above-the-fold image, static rendering for the landing page, prefetch app routes on link hover and on rail mount. Try `reactCompiler: true`; keep it only if build and all tests pass. Budgets (measure and report; explain and fix anything over): first-load JS at most 170 KB gzipped for the landing route and 220 KB for app routes; on a throttled run (Fast 4G, 4x CPU slowdown, 390x844 viewport) LCP at most 2.5 s, CLS at most 0.05, no long task over 200 ms while scrolling the landing page.

---

## 7. Pages

### 7.1 Documents (home, the most important screen)

Purpose: put personal documents in, ask questions in plain language, get the exact value with its source.

Layout (desktop): page title "Documents" and an Upload button; below it the ask box; below that the answer area; below that "Your documents" with filter, Select and the list. On phones the same order, single column.

Ask box:
- A text area that grows to 4 lines. Enter asks, Shift+Enter adds a line. Max 1000 characters. Press `/` anywhere on the page to focus it.
- Scope control: "All documents" by default, or pick specific documents (sends `document_ids`).
- Mode switch: "Answer" (calls `POST /documents/ask`) and "Find passages" (calls `POST /documents/search`, shows excerpts with document name and page, no model involved).
- While waiting: skeleton lines and the text "Searching your documents". After 10 s add "The local model is slow to start. This can take a moment." Do not invent progress.
- Answer view: the answer text; then a verification line. If `grounded` is true: "Checked against your documents". If false: "Couldn't verify this answer" followed by every item in `warnings`. If `needs_visual_verification` is true show a clear banner: "This came from a scan. Check the original before relying on it." If the answer is the not-found message, show it plainly with two suggestions (upload the document, or rephrase). Citations are chips "<document name>, page N"; selecting one opens the viewer drawer at that page with the snippet highlighted.
- Keep the last 10 question-and-answer pairs on screen in memory only (never persisted). A "Clear" button empties them.
- Errors: 503 shows "The local model is busy or starting. Try again in a moment." and keeps the question in the box.

Upload:
- Button plus drag and drop anywhere on the page (an overlay appears while dragging). Multiple files. Client checks: allowed extensions `.pdf .docx .txt .md .csv .xlsx .pptx .png .jpg .jpeg .gif .webp .tiff`, size at most 50 MB (put 50 in one config constant with a comment that it mirrors the backend limit). Rejected files get an inline reason, not a silent drop.
- Each upload shows name, a real progress bar from XHR, then the row appears with status `processing`; poll `GET /documents/{id}` every 2 s (back off to 5 s after 30 s, stop after 5 minutes) until `ready` or `failed`.

List:
- Row: file-type icon, display name, status chip (Processing with spinner, Ready, Failed with a Retry button), page count, size, uploaded date (IST), and small chips: "Scanned" when `has_ocr` is true or unknown, and "Basic search only" when `semantic_index` is not `ready`.
- Filter box (debounced, filters by name). Page size 50 with "Show more".
- Select mode: a "Select" button toggles checkboxes on every row (and a "Select all loaded" control, plus shift-click range selection). A sticky bar shows "N selected", a Delete button and Cancel. Delete opens a confirm dialog: "Delete N documents?" listing the first three names and "and M more", with the text "This permanently deletes the files, their text and their search data. This can't be undone." Focus starts on Cancel. Confirming calls `POST /documents/bulk-delete`, removes the rows optimistically, then shows "Deleted N documents" (and handles `not_found` ids quietly). After a delete show an inline hint "Space is freed once you compact the database" with a "Compact now" button (`POST /system/compact`, then show the bytes reclaimed).
- Empty state: "Add your first document. Drop in a PDF, a photo of a card, a Word file or a spreadsheet. Everything stays on this computer." with an Upload button.

Viewer drawer (opens from a row or a citation): document name, page selector (from `/pages`), the extracted text of that page (from `/chunks?page=`), previous and next page, the highlighted snippet when opened from a citation, a banner "Text read from a scan may contain mistakes. Check the original." when the page comes from OCR. Actions: "Suggest memories from this document" (calls `suggest-memory`, then says how many are waiting for review with a link to Memory), Delete (confirm), Retry when failed. There is no original-file preview endpoint, so the drawer shows extracted text only; say so in PROGRESS.md as a known gap.

### 7.2 Chat

- Two panes (list and thread; on phones the list is a full screen that opens a thread).
- Conversation list: newest first, "New chat" button, paginated. "Select" button toggles multi-select with the same sticky bar and confirm dialog as Documents; confirming calls `POST /conversations/bulk-delete` (permanent). Confirm text: "Delete N chats? This permanently deletes the chats and every message in them. This can't be undone." Memories that were saved from these chats are kept; say so in the dialog.
- Thread: messages in order with IST time on hover or focus; assistant messages rendered as markdown (dynamic import, safe); a Copy button per message.
- Composer: Enter sends, Shift+Enter newline, character counter appears near 32,000, Send disabled when empty or while streaming. While streaming the Send button becomes Stop (aborts the request).
- Sending: the user message appears immediately (optimistic); an assistant bubble streams token by token using the SSE parser. Show "Thinking" with a quiet elapsed-seconds counter after 3 s (a cold local model can take over 10 s). If the stream ends with `[ERROR: ...]`, show the message in the bubble with a Retry button and keep the user's text. 503 shows the model-busy message with Retry.
- Auto-scroll to the newest token unless the person has scrolled up; then show a "Jump to latest" button.
- Do not claim which memories or documents were used (the API does not say). Do not add a web-research toggle.
- Empty state: "Start a conversation. Your documents and approved memories are used automatically when they help."

### 7.3 Memory

- Tabs: "To review" (with a count) and "Saved". A search box on Saved (debounced, calls `/memory/search`, minimum 2 characters).
- To review: each item shows the text, category, where it came from (chat or document) and when. Actions: Approve, Reject. Editing is only possible after approval (the API refuses edits to pending items); explain this in a short note.
- Saved: each item shows text, category, source, approved date, expiry for temporary items. Actions: Edit (text and category), Delete (confirm; permanent).
- "Add a memory" form: text (max 2000), category. Saved immediately as approved.
- Empty states: "Nothing to review. Suggestions appear here after you chat or when you ask for memories from a document." and "No saved memories yet."

### 7.4 Work

- Two sections on one page: Projects and Tasks; on phones, two tabs.
- Projects: list with name, status, priority, dates; New project, Edit, Archive (confirm: "Archive this project? Its tasks are kept."). Filter by status. Choosing a project filters the task list.
- Tasks: sorted by due date; columns title, project, priority, status, due (IST). Overdue shows the word "Overdue" with an icon. Priority and status are always words, not just colours. Filters: status and project.
- Task form (dialog): title, description, project, priority, due date and time, reminder date and time. Date-time inputs are interpreted as IST and sent as `"YYYY-MM-DD HH:MM"`. Client validation matches the server: a reminder needs a due time and must be before it.
- Actions: Complete (optimistic), Edit, Delete (confirm; "Delete this task?"), History drawer showing the real event list (created, updated, rescheduled, status changed, completed, reminder sent) with human-readable old and new values and IST times.
- Show a quiet note on the task form: "Reminders by email work only if email is set up." Do not claim a reminder was delivered.
- Empty states with one action each.

### 7.5 Dashboard

Greeting by IST time of day ("Good morning, Rahil"; the owner name comes from one config constant, `OWNER_NAME`). Sections, each loaded independently:
- Due soon: tasks due in the next 48 hours plus overdue ones (`/tasks/due-soon?within_hours=48`), with a Complete action.
- Active projects: name, priority, status.
- Waiting for you: count of memories to review, linking to Memory.
- Recent documents: the five newest with status.
- System: database and local model dots with words, linking to Status.
- "Summarise my day" button: runs the `daily_summary` agent on demand and shows its summary text and counts. Never run it automatically.

### 7.6 Status

Everything here comes from real endpoints; show only what they return.
- Services: database, local model (available, default model ready, installed models), web research (configured or not, shown as information, not an error), and a visible banner when `dev_auto_session` is true: "Sign-in is skipped (development session)."
- Storage: database size, files size, backups size, counts of documents, chunks and search vectors.
- Actions: "Compact database" (confirm; then show bytes before and after) and "Rebuild search index" (`/documents/reindex`; show counts).
- Background jobs: table from `/jobs` (type, status, attempts, scheduled IST, error), refresh every 30 s while the tab is visible, plus a Refresh button.
- No log-out control for now.

---

## 8. Landing experience (route `/`)

Entry: a minimal top bar with the wordmark and one link "Enter". No sign-in link. Every "Enter" goes to `/documents`.

Render the page statically; interactive parts are small client components. Palette: linen background, walnut text, clay accents. All copy lives in `src/content/landing.ts`.

Background (the one bold element): a fixed `<canvas>` layer behind the content, `aria-hidden`, pointer events off. It draws 7 thin curved strands on desktop and 4 on narrow screens, in clay and amber at low alpha on linen, drifting slowly (small sine offsets on Bezier control points). Scroll progress `p` (0 to 1 over the page) drives convergence: strands pull toward one vertical line at the horizontal centre; near the end they overlap into a single bright amber line that rises into the arch doorway of the final section, and the page background shifts from linen to walnut between `p = 0.82` and `p = 1`. Implementation rules: Canvas 2D only (no three.js, no WebGL); no CSS gradients, use alpha strokes (a wider low-alpha stroke fakes glow); cap device pixel ratio at 1.5; pause when the tab is hidden or the canvas is off-screen; limit to 30 fps when `navigator.hardwareConcurrency <= 4`; with reduced motion, draw one static frame and stop animating (convergence may update only on resize). Keep main-thread cost low enough to meet the long-task budget.

Reveal behaviour (the rule you were given): each text block fades in once as it enters view, then stays; it never re-animates until the page is refreshed. Use this component (finish and test it):

```tsx
'use client';
import { LazyMotion, MotionConfig, domAnimation, m, useInView, type Variants } from 'motion/react';
import { useRef, type ReactNode } from 'react';

const group: Variants = {
  hidden: { opacity: 0 },
  visible: { opacity: 1, transition: { staggerChildren: 0.09 } },
};
const item: Variants = {
  hidden: { opacity: 0, y: 14, filter: 'blur(10px)' },
  visible: { opacity: 1, y: 0, filter: 'blur(0px)',
             transition: { duration: 0.7, ease: [0.16, 1, 0.3, 1] } },
};

export function Reveal({ children, className }: { children: ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const seen = useInView(ref, { once: true, margin: '0px 0px -250px 0px' });
  return (
    <MotionConfig reducedMotion="user">
      <LazyMotion features={domAnimation}>
        <m.div ref={ref} className={className} variants={group}
               initial="hidden" animate={seen ? 'visible' : 'hidden'}>
          {children}
        </m.div>
      </LazyMotion>
    </MotionConfig>
  );
}
export const RevealItem = ({ children, className }: { children: ReactNode; className?: string }) =>
  <m.div variants={item} className={className}>{children}</m.div>;
```

`once: true` and the `-250px` margin are required. The 700 ms duration and blur are allowed on the landing page only. Text must be readable without JavaScript animation (use `noscript` or ensure content is in the HTML and visible if hydration fails).

Boot line (once per browser session, key `rm.boot.seen`, skippable by click or Escape, announced with `role="status"`): a short overlay whose lines resolve from real data, never from timers alone. It requests `GET /api/v1/health` (3 s timeout). Lines, in sentence case: "Starting the core" (resolves when the API answers), "Connecting to your local model" (resolves when `ollama.available` is true), "Opening your workspace" (resolves when `database` is `connected`), then "Ready" only if all three succeeded. Any failure shows the honest line instead, for example "The local model is offline. Chat will not work until it starts.", and the Enter link still works. Add at most 400 ms of minimum display per line so it is readable. If the API is unreachable, show "Can't reach the R Matrix server" and continue to the page.

Sections and copy (use exactly; edit only through `landing.ts`):

1. Hero. Title "R Matrix". Subtitle "Personal AI Command Center". Tagline "One Intelligence. Your Entire Digital World." Lede: "Your documents, conversations, memory and projects, answered by one assistant that runs on your own machine." Button "Enter R Matrix".
2. Intro: "Your life is scattered across files, chats and notes. R Matrix brings them into one private place and answers from them, with the page it read."
3. Greeting: "Hi Rahil. R Matrix is ready." then "It runs on your machine, behind your login, and checks every answer against your own files." If `frontend/public/portrait-source.jpg` exists at build time, show it in an arch frame (converted to AVIF and WebP, with width and height set); if not, omit it with no placeholder.
4. Capabilities. Available now (each one line, in an arch-framed line illustration plus text): Documents: "Ask a question. Get the exact value and the page it came from." Chat: "A local assistant that answers with your documents and memory in mind." Memory: "Facts it suggests and you approve. Nothing is kept without your say." Projects and tasks: "Deadlines in Indian time, reminders that survive a restart, a real history." Then a quieter row marked "Coming soon": Web research: "Current sources with links, when you switch it on." Remote access: "Check your day from Telegram." Agents: "Specialised helpers that ask before they act."
5. Proof, three large serif statements: "Designed and built by one person, in his first semester." / "{N} automated tests. A 12-point security audit. Backups that restore." / "Every answer shows the page it came from." Then small: "Rahil Wankhede, B.Tech CSE, SSTC Bhilai." `{N}` must be the real current test count: obtain it from `python -m pytest --collect-only -q` and store it in `landing.ts` with a comment saying where it came from.
6. Mirror Hall: full-screen walnut section, a large arch doorway outlined in amber, the converged amber line inside it. Heading "Welcome to the Mirror Hall." Sub "Everything you've given R Matrix, in one view." Button "Enter" (linen fill, walnut text) leading to `/documents`.

Images: no stock photos and no hotlinked images. Illustrations are inline SVG line drawings in the palette (documents, chat, memory, tasks) inside arch frames. Any raster image must be local and served through `next/image`. A real screenshot of the app can replace an illustration later.

Accessibility: skip link, one `h1`, logical headings, canvas hidden from assistive tech, boot overlay dismissible by keyboard, all text meets contrast on both linen and walnut.

---

## 9. Testing and measurement

Unit (vitest): SSE parser (multi-line data, split chunks, `[DONE]`, `[ERROR: ...]`, CRLF), timestamp handling (no `Z` means UTC, IST formatting, date rollover), error-envelope mapping, upload validation, reveal configuration values.

End-to-end (Playwright with system Edge, `playwright-core`): a harness in `e2e/support` that creates a temporary directory, runs `alembic upgrade head` against a temporary database, creates a throwaway owner with a randomly generated password held only in the harness's process memory, seeds fictional demo data, starts the backend on 8100 (`DEV_AUTO_SESSION=true`, Telegram empty, `ALLOWED_ORIGINS=http://localhost:3100`) and the built frontend on 3100 (`NEXT_PUBLIC_API_BASE=http://localhost:8100`), and tears everything down afterwards. Cover: dev session established; upload a text file and see Processing then Ready; ask a question and see the answer, the verification line and a citation that opens the viewer at the right page; scan path shows the "check the original" banner (use a generated PNG); Select two documents and delete them, confirm the rows, files and search data are gone (API check); chat: create, stream a reply token by token (assert the text grows over time), Stop, Select and permanently delete two chats; memory: add, approve, edit, delete; work: create project and task with IST due time, check the stored UTC value through the API, complete, view history; Status shows real health and storage; landing: boot line, reveal plays once (scroll away and back, assert no second animation), strands canvas present, reduced-motion emulation gives a static page.

Quality checks: axe-core on every page at 1280 and 390 widths with zero serious or critical violations; keyboard-only run of upload, ask, select and delete; screenshots of every page at 1280x800 and 390x844 saved to `docs/frontend/screenshots/` (fictional data only).

Performance (Playwright plus Chrome DevTools Protocol): run the landing page and the Documents page under Fast 4G and 4x CPU slowdown at 390x844; report LCP, CLS, long tasks and transferred JS; also run once with the network offline to confirm error states. Report `next build` route sizes.

Backend regression: full suite with Telegram empty at the end of Stage A and Stage H.

---

## 10. Stages

A. Backend dev session, OpenAPI export (section 4).
B. Foundation: scaffold, pinned dependencies, tokens, fonts, `next.config` (AVIF, CSP), API client and types, session provider (dev session), query client, SSE parser, time helpers, primitives, shell, e2e harness, a smoke test.
C. Documents (section 7.1). Then STOP for review.
D. Chat.
E. Memory and Work.
F. Dashboard and Status.
G. Landing experience.
H. Hardening: performance and accessibility passes, slow-network and phone runs, README frontend section (how to start backend and frontend, ports, env files), `docs/frontend/LOGIN_LATER.md`, final report.

Each stage ends with: typecheck, lint, unit tests, that stage's end-to-end tests, a PROGRESS.md update and a local commit.

---

## 11. Final report format

Per stage: status word, evidence, commit hash. Then: test counts (backend, vitest, Playwright, axe); route size table; performance measurements against the budgets; the screenshot list; every discrepancy between this spec and `openapi.json`; every deviation from this spec with the reason; known gaps (for example no original-file preview); what is BLOCKED; the exact commands to start everything locally; the list of files that must change when login is added. Do not push. Do not merge.

---

## 12. Login later (write this into `docs/frontend/LOGIN_LATER.md`)

When the frontend is finished, add sign-in in one pass:
1. Add `/login` with username and password, then a six-digit code step (`/auth/login`, `/auth/verify-otp`), a Log out control (`/auth/logout`), and redirect to `/login` on a 401 from `/auth/session`.
2. Replace the dev-session branch inside `SessionProvider` with the real flow; keep the CSRF token handling.
3. Delete `POST /api/v1/dev/session`, the `DEV_AUTO_SESSION` setting, its startup check, its tests, the health field, the Status banner and the `NEXT_PUBLIC_DEV_AUTO_SESSION` variable.
4. Telegram must be configured for real code delivery (outside development the backend refuses to log in without it).
5. Add end-to-end tests for login, wrong code, expired code, logout and the 401 redirect.
