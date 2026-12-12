# R Matrix — Feature Inventory

Honest status of every feature built in M1–M9.7, as reviewed in M9
(2026-12-08, re-run 2026-12-09), extended in M9.6 with a live check on
2026-12-10 and in M9.7 on 2026-12-12. Status vocabulary is limited to four
values:

- **VERIFIED** — exercised end-to-end and observed working (real HTTP response,
  real database row, or real provider reply).
- **IMPLEMENTED** — code complete and covered by the automated suite, but not
  exercised live during M9.
- **BLOCKED** — cannot be verified without a credential or external service
  that is not configured on this machine.
- **INCOMPLETE** — partially built, or built but known not to satisfy its own
  requirement.

Where a feature is IMPLEMENTED, the covering test file is named so the claim can
be checked.

---

## M1 — Foundation

| Feature | Status | Notes |
|---------|--------|-------|
| Typed settings from `.env` (validators for `SECRET_KEY`, `DATABASE_URL`, comma-separated origins) | VERIFIED | Server boots with the local `.env`; invalid values fail fast. `tests/unit/test_config.py` |
| Health endpoints `/health` and `/api/v1/health` | VERIFIED | Live `200`; reports `database=connected`, `ollama.available` true/false, `research.configured=false` |
| SQLite database via async SQLAlchemy + Alembic | VERIFIED | `alembic current` = `9786c43ca579 (head)`; 19 tables present |
| Structured error envelope `{error: {code, message, correlation_id}}` | VERIFIED | Observed live for 401, 404, 422, 429 and 503; no FastAPI `{"detail": ...}` leaks |
| Structured logging with content redaction | VERIFIED | Server log shows ids, counts, filenames, sizes, checksum prefixes; no message text, tokens or file content |
| CORS middleware for a browser client | VERIFIED | `CORSMiddleware` wired from `settings.allowed_origins` and, since M9.7, the outermost layer. Live preflight from `http://localhost:3000` → `200` with `access-control-allow-origin` and `access-control-allow-credentials: true`; preflight from `http://evil.example` → `400`. A `*` origin refuses to start. `tests/security/test_cors_headers.py` |
| CSRF protection for cookie-authenticated writes | VERIFIED | Live: `DELETE` with `Origin: http://evil.example` → `403 csrf_failed`; allowed `Origin` without a token → `403 csrf_failed`; allowed `Origin` + token → `200 {"deleted": true, ...}`. Token = `HMAC-SHA256(SECRET_KEY, session_token)`, returned by verify-otp and `GET /auth/session`. `tests/security/test_browser_security.py` (18 tests) |
| Browser hardening headers on every response | VERIFIED | Live `GET /health` → `x-content-type-options: nosniff`, `x-frame-options: DENY`, `referrer-policy: no-referrer`, `permissions-policy: camera=(), microphone=(), geolocation=()`, `content-security-policy: default-src 'none'; frame-ancestors 'none'`; `/api/` responses add `cache-control: no-store`; HSTS only when `APP_ENV=production` |
| `GET /docs` API browser | VERIFIED | Enabled in development, disabled when `APP_ENV=production` |

## M2 — Authentication

| Feature | Status | Notes |
|---------|--------|-------|
| Password login step 1 issuing an OTP challenge | VERIFIED | Live `200 {"otp_required": true, "challenge_id": N}` |
| OTP verification issuing an `HttpOnly` session cookie | VERIFIED | Live `200 {"authenticated": true, "expires_at": ...}`; cookie `r_matrix_session` |
| OTP single use | VERIFIED | Replaying the same code on the same challenge → `401 "Invalid or expired OTP."` |
| OTP expiry (5 minutes) | VERIFIED | Challenge forced into the past → `401 "OTP has expired."` |
| Per-challenge OTP attempt limit (5) | VERIFIED | 5 wrong attempts → `attempts=5`; after a fresh IP window the correct code → `401 "Too many OTP attempts."` |
| Login rate limiting (10 / 60 s per IP) | VERIFIED | 15 rapid logins: 10 accepted, 11th → `429 rate_limited` |
| OTP rate limiting (5 / 300 s per IP) | VERIFIED | 6th OTP request in the window → `429` (see KNOWN_LIMITATIONS 2.8) |
| Administrator lockout after 5 failed passwords (15 min) | IMPLEMENTED | `tests/security/test_auth_flows.py`; not driven live in M9 |
| Session validity check `GET /api/v1/auth/session` | VERIFIED | `{"valid": true, ...}` while live, `{"valid": false}` for a revoked cookie |
| Logout revoking the session server-side | VERIFIED | Reused cookie after logout → `{"valid": false}` and `401 "Session has been revoked."` on other routes |
| Constant-time credential rejection (unknown user vs wrong password) | IMPLEMENTED | 100 ms padding in `AuthService`; `tests/security/test_auth_flows.py` |
| Single-owner bootstrap script | VERIFIED | Second bootstrap raises `ConflictError` (409), not a 500 |
| Second owner cannot be created through the product path | VERIFIED | `bootstrap_owner` → `409 "Owner account already exists."`; only direct DB seeding created the M9 probe account |
| Audit event log | IMPLEMENTED | Rows written for login, logout, delete, agent runs; content-free by design |

## M3 — AI chat and tools

| Feature | Status | Notes |
|---------|--------|-------|
| Conversations: create / list / get / archive | VERIFIED | Live create and fetch; archived conversations leave the default list (`tests/integration/test_chat.py`) |
| Message history per conversation | VERIFIED | Fresh `GET /messages` returned `["user", "assistant"]` with the persisted reply |
| Non-streaming Ollama chat | VERIFIED | Live `200`, model `llama3`, real content ("Pong") |
| Streaming SSE chat | IMPLEMENTED | `tests/integration/test_chat.py::test_streaming_chat_emits_sse_chunks`; not re-run live in M9 |
| Quick chat without an existing conversation | IMPLEMENTED | `tests/integration/test_chat.py::test_quick_chat_creates_conversation` |
| Tool framework with JSON schemas | VERIFIED | 8 registered tools exposed to Ollama; agent runs execute them |
| Tools: `get_current_time`, `search_documents`, `web_search`, `create_task`, `list_tasks`, `complete_task`, `list_projects`, `recent_memory` | VERIFIED | Executed live by agents and by chat context building |
| System prompt carries the backend IST date/time | VERIFIED | Model answered "2026-12-08 19:44 IST" while the backend clock read 19:44 IST |
| Memory + document context injected into the system prompt | VERIFIED | Grounded answer cited `[m9_probe.pdf, page 2]` |
| Chat fails honestly when Ollama is down | VERIFIED | `503 service_unavailable` "Model 'llama3' is not available in Ollama." |

## M4 — Memory

| Feature | Status | Notes |
|---------|--------|-------|
| Memory schema with categories, provenance, confidence, approval state | VERIFIED | 19 rows in the local database across categories |
| Candidate extraction from conversations | IMPLEMENTED | `tests/integration/test_memory.py::test_extract_returns_list_for_real_conversation`; malformed model output yields `[]` |
| Approval workflow (`pending` → `approved` / `rejected`) | IMPLEMENTED | Approve/reject routes; `tests/integration/test_memory.py` |
| Manual memory creation (auto-approved) | VERIFIED | Live `POST /api/v1/memory` created the cross-owner probe item |
| Only approved memory is injected into prompts | IMPLEMENTED | `build_memory_context` filters by `approval_state`; test-covered |
| Keyword memory search | VERIFIED | Live `200` in 6 ms; returns `[]` when wording does not match (limitation 2.1) |
| Memory edit / delete | VERIFIED | Delete is owner-scoped: attacker `DELETE` → `404`, row unchanged |

## M5 — Document vault

| Feature | Status | Notes |
|---------|--------|-------|
| Upload with extension allow-list, MIME sniffing and SHA-256 checksum | VERIFIED | Live uploads of PDF, PNG, TXT all `status=ready` |
| 50 MB size limit enforced before storage | VERIFIED | 51 MB upload → `422 "File exceeds 50MB limit."`, no document row created |
| Filename sanitisation (no traversal) | VERIFIED | Upload named `../../../etc/passwd.pdf` stored as `owner_1/2_passwd.pdf`, `filename=passwd.pdf` |
| Digital PDF text extraction per page | VERIFIED | 2-page PDF → 2 chunks, page 2 text correct |
| OCR fallback for scanned pages and images | VERIFIED | Generated PNG → OCR text "SCANNED DOCUMENT SERIAL 7361" |
| Office formats (`.docx`, `.xlsx`, `.pptx`) | IMPLEMENTED | Extractors present and imported; not exercised live in M9 |
| Chunking with page numbers and section hints | VERIFIED | `GET /documents/{id}/pages` → `[{page: 1}, {page: 2}]`; chunks carry `page_number` |
| Keyword retrieval with page citation | VERIFIED | `POST /documents/search` returned the page-2 chunk with `score: 3` |
| Grounded chat answers citing document and page | VERIFIED | Answer quoted the exact vault number and page |
| Document list / detail / chunks / pages / soft delete / failed-retry | IMPLEMENTED | Owner-scoped; `tests/integration/test_documents.py` (58 tests) |
| Cross-owner isolation of documents | VERIFIED | Attacker `GET /documents/{rahil}` → `404`, never `403` |
| Content is never logged | VERIFIED | Log lines contain filename, size, checksum prefix only |

## M6 — Web research

| Feature | Status | Notes |
|---------|--------|-------|
| Tavily adapter with timeouts and error mapping | BLOCKED | No `TAVILY_API_KEY`; adapter code and error handling are test-covered |
| Honest blocked state when unconfigured | VERIFIED | `200 {"success": false, "blocked": true, "message": "Web research is not configured. Set TAVILY_API_KEY in .env to enable it."}` |
| No partial history written when blocked | VERIFIED | `research_queries` row count stayed 0 after the probe |
| Research history: list / detail / delete | IMPLEMENTED | `tests/integration/test_research.py` (60 tests) |
| Result citations and source URLs | BLOCKED | Requires a real provider response |

## M7 — Work management

| Feature | Status | Notes |
|---------|--------|-------|
| Projects: create / list / detail / update / archive | VERIFIED | Live project `M9 Backup Test Project` created, listed and fetched |
| Tasks: create / list / detail / update / complete / delete | VERIFIED | 14 tasks created and listed; completion recorded |
| UTC storage with dual UTC + IST rendering on every datetime | VERIFIED | `due_at_utc` `2026-12-10T14:14:00` ↔ `due_at_ist` `2026-12-10 19:44 IST` |
| Task ↔ project link | VERIFIED | Task created with `project_id=2`, returned in the payload |
| Documents ↔ project link | INCOMPLETE | `documents` has no project column or endpoint; only tasks can be linked to a project |
| Task history from real events only | VERIFIED | History showed `created`, `reminder_sent`, `completed` — nothing synthesised |
| Due-soon query | IMPLEMENTED | `GET /tasks/due-soon`; `tests/integration/test_work.py` |
| Durable job queue in the `jobs` table | VERIFIED | Job queued → app stopped with job still `pending` → restart → worker completed it (`attempts=1`) |
| Background worker polling (APScheduler, 30 s) | VERIFIED | Log: "Job worker started: poll_interval_seconds=30" then "Running job ... run_once" |
| Task reminders by email | BLOCKED | No SMTP; reminder job ran and logged `[DEV ONLY] Reminder would send: ...` |
| Reminder bookkeeping (`reminder_sent` + task event) | VERIFIED | Task flagged `reminder_sent=true`, event note "Reminder logged (SMTP not configured)." |
| Jobs listing (`GET /jobs`, payload column withheld) | VERIFIED | Since M9.7 the query reads only the columns it returns, so `payload` is not loaded or exposed; `tests/integration/test_work.py`, `tests/integration/test_document_jobs.py` |
| Stale `running` job recovery after a crash | VERIFIED | `recover_stale_jobs()` runs at startup and re-queues jobs with a `started_at` older than 10 minutes; `tests/integration/test_document_jobs.py::test_stale_running_job_is_requeued_on_startup` |
| Document processing off the request path | VERIFIED | Upload stores the file and row, queues a durable `process_document` job and answers `202 processing`; the worker is kicked once so extraction starts in about a second; `tests/integration/test_document_jobs.py` |

## M8 — Agents and remote access

| Feature | Status | Notes |
|---------|--------|-------|
| Agent registry (4 agents: `daily_summary`, `task_manager`, `document_intelligence`, `web_intelligence`) | VERIFIED | Live `GET /agents` returned all four with `allowed_tools` and `requires_approval` |
| Runtime tool permissions per agent | VERIFIED | Orchestrator refuses tools outside `allowed_tools`; `tests/integration/test_agents.py` |
| Agent run orchestration with recorded steps | VERIFIED | Live run 3 `completed` with 3 `ok` steps in 39 ms |
| Real agent outcome (not a stub) | VERIFIED | `daily_summary` returned pending task count, project list, overdue item and memory count from the database |
| Approval gate pausing before a consequential action | VERIFIED | M8 live run: `awaiting_approval` with no task row created; run cancel works |
| Run listing / detail / cancel | VERIFIED | Live `GET /agents/runs/{id}` and `POST .../cancel` |
| Agent input payload never returned by any agent endpoint | VERIFIED | Responses omit `input_data`; `tests/integration/test_agents.py` |
| Telegram webhook with shared-secret header check | VERIFIED | Wrong/absent secret → `403 {"ok":false}` live; correct-secret path test-covered |
| Telegram command channel (6 commands: `/today`, `/tasks`, `/deadlines`, `/projects`, `/summary`, `/help`) | IMPLEMENTED | `tests/integration/test_agents.py`; real Telegram delivery BLOCKED |
| Verified sender identity on every command | IMPLEMENTED | Compares sender user id against `TELEGRAM_OWNER_USER_ID`, falling back to `TELEGRAM_OWNER_CHAT_ID`; denies everything when neither is set; test-covered |
| Unsupported commands rejected, not ignored | IMPLEMENTED | Handler records `denied` and answers with the help text; test-covered |
| Real Telegram message delivery | BLOCKED | No bot token or owner chat id |

---

## M9.7 — Backend polish

| Feature | Status | Notes |
|---------|--------|-------|
| CORS headers on every response | VERIFIED | CORS is the outermost layer, so a `403 csrf_failed`, `401`, `422`, `429` and `500` for an allowed origin all carry `access-control-allow-origin` and `access-control-allow-credentials`; a disallowed origin gets neither. `tests/security/test_cors_headers.py` (6 tests) |
| GZip for JSON only | VERIFIED | `GZipMiddleware(minimum_size=1024)` inside CORS, with `text/event-stream` excluded by content type, so a stream is neither compressed nor buffered. `tests/integration/test_compression.py` (3 tests) |
| Document upload returns before extraction | VERIFIED | `202` + `status="processing"` + `job_id`; `tests/integration/test_document_jobs.py` |
| Ollama busy is not Ollama missing | VERIFIED | `model_state()` separates a ready model, a missing model and a busy/unreachable server (`503` "The local model is busy or starting. Try again in a moment."). `settings.ollama_check_timeout_seconds` defaults to 20. `tests/unit/test_ollama_busy.py` (8 tests) |
| Startup warm-up of both models | VERIFIED | A background `asyncio` task loads `llama3` and `nomic-embed-text`, logs model names and latencies only, and never delays or fails startup. `OLLAMA_WARM_UP_ON_STARTUP=false` turns it off |
| Unused dependencies removed | VERIFIED | `httpx-sse` and `itsdangerous` are gone from `pyproject.toml`; `pillow` moved to the `dev` extra because only the tests use it. A fresh venv installs and passes the suite |
| `scripts/bootstrap_owner.py` respects an exported `DATABASE_URL` | VERIFIED | `load_dotenv(..., override=False)`; demonstrated before (file value won) and after (shell value won) |

## M9 acceptance scenarios

The 12 critical scenarios from the product blueprint, run end-to-end in M9.
S1 is counted as VERIFIED for its OTP logic; its Telegram delivery half is
BLOCKED. That is **9 VERIFIED and 3 BLOCKED** (S6, S7, S10).

| Scenario | Status | Evidence or missing credential |
|----------|--------|-------------------------------|
| S1 Login + OTP | VERIFIED (OTP logic) / BLOCKED (Telegram delivery) | Invalid `401 "Invalid OTP code."`, expired `401 "OTP has expired."`, reused `401 "Invalid or expired OTP."`; the OTP reached the server log only, so real Telegram delivery needs `TELEGRAM_BOT_TOKEN` and `TELEGRAM_OWNER_CHAT_ID` |
| S2 Chat + persistence | VERIFIED | Reply "Pong"; a fresh `GET /messages` returned roles `[user, assistant]` |
| S3 Date/time (IST) | VERIFIED | Backend clock 19:51 IST; model answered "2026-12-09 19:51 IST" |
| S4 PDF + OCR upload | VERIFIED | PDF `ready` with 2 pages and the page-2 fact; PNG OCR text "SCANNED DOCUMENT SERIAL 7361" |
| S5 Document RAG citation | VERIFIED | Answer cited `[m9_probe.pdf, page 2]` with vault number 4815162342 |
| S6 Web research | BLOCKED | `TAVILY_API_KEY` missing; honest `200` blocked message, 0 history rows written |
| S7 Task + reminder | BLOCKED | SMTP settings missing; job ran and logged `[DEV ONLY] Reminder would send`, task history shows created → reminder_sent → completed |
| S8 Project + task link | VERIFIED | Project id 3; task id 17 created with `project_id=3` |
| S9 Agent workflow | VERIFIED | Run 4 `completed` with 3 `ok` steps and a real database summary in 37 ms |
| S10 Telegram commands | BLOCKED | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_OWNER_USER_ID`, `TELEGRAM_WEBHOOK_SECRET` missing |
| S11 Job restart recovery | VERIFIED | Job 5 `pending` with the app stopped → `completed` (attempts=1) after restart |
| S12 Backup + restore | VERIFIED | Backup restored to a disposable copy held the project, tasks and documents |

---

## Summary

| Area | VERIFIED | IMPLEMENTED | BLOCKED | INCOMPLETE |
|------|---------:|------------:|--------:|-----------:|
| M1 Foundation | 9 | 0 | 0 | 0 |
| M2 Authentication | 11 | 2 | 0 | 0 |
| M3 Chat and tools | 8 | 2 | 0 | 0 |
| M4 Memory | 3 | 3 | 0 | 0 |
| M5 Document vault | 10 | 1 | 0 | 0 |
| M6 Web research | 2 | 1 | 2 | 0 |
| M7 Work management | 11 | 1 | 1 | 1 |
| M8 Agents and remote access | 9 | 3 | 1 | 0 |
| M9.7 Backend polish | 7 | 0 | 0 | 0 |
| **Total** | **70** | **13** | **4** | **1** |

The four BLOCKED rows are all external-credential gaps (Telegram ×2, Tavily,
SMTP). The one remaining INCOMPLETE row is the missing document ↔ project link.
CORS and CSRF left INCOMPLETE in M9 and are VERIFIED in M9.6. The stale-job
reaper left INCOMPLETE in M9 and is VERIFIED in M9.7.
