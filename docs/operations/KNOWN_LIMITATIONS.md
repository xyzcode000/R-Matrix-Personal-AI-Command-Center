# R Matrix — Known Limitations

Status as of M9.7 (Backend Polish), verified on 2026-12-12 against a live
`uvicorn` process on `127.0.0.1:8000`, the local SQLite database and the test
suite. The M9 (System Hardening) items below were verified on 2026-12-08 and
re-verified on 2026-12-09; the M9.6 browser-security items on 2026-12-10.

This document lists what does not work yet, what cannot be verified without
external credentials, and which limits are deliberate. Nothing here is a
marketing summary: every item below was observed in the running system or in
the code.

---

## 1. Blockers — require external credentials to verify

These paths are implemented and covered by the test suite, but their real-world
half has never run on this machine because the credentials are absent.

| Blocker | Missing configuration | What is unverified | What *is* verified |
|---|---|---|---|
| Telegram OTP delivery | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_OWNER_CHAT_ID` | A real `sendMessage` call, and an OTP arriving on the owner's phone | The dev fallback writes `[DEV ONLY] OTP for challenge N: ######` to the server log and login completes; delivery-failure handling is test-covered |
| Telegram remote commands | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_OWNER_USER_ID` (or `TELEGRAM_OWNER_CHAT_ID`), `TELEGRAM_WEBHOOK_SECRET` | A real webhook update from Telegram, and a real reply | `POST /api/v1/telegram/webhook` returns `403 {"ok":false}` for a wrong/absent secret; command parsing, the owner-identity check, `/help` and the other five commands are test-covered |
| Web research (Tavily) | `TAVILY_API_KEY` | Real search results and source URLs | `POST /api/v1/research/search` returns an honest `200` with `{"success": false, "blocked": true, "message": "Web research is not configured. Set TAVILY_API_KEY in .env to enable it."}` and writes **no** `research_queries` row (checked: 0 rows after the probe) |
| Email reminders (SMTP) | `SMTP_HOST`, `SMTP_USER`, `SMTP_PASS`, `SMTP_SENDER`, `REMINDER_EMAIL` | A real email arriving in an inbox | The reminder job runs, logs `[DEV ONLY] Reminder would send: ...`, marks `tasks.reminder_sent = true` and records a `reminder_sent` task event (note: "Reminder logged (SMTP not configured).") |

**Consequence:** the two-step login flow works only because `APP_ENV=development`
allows the dev-log fallback. With `APP_ENV=production` and no Telegram
credentials, `POST /api/v1/auth/login` fails closed with
`503 service_unavailable` ("OTP delivery not configured") — by design, not a bug.

---

## 2. Known technical limits

### 2.1 Memory search is keyword-based; document search is semantic
Documents changed in M9.5: `app/services/documents/vectors.py` stores one
float32 vector per chunk per embedding model in `chunk_embeddings`, and
`search_documents` ranks by cosine similarity with a keyword fallback. A
missing embedding model leaves the document `semantic_index="pending"` and
searchable by keyword only.

Memory did not change. `MemoryRepository.search_approved` still matches words
against `memory_items.content`, and `embedding_status` stays `pending`/`skipped`
because nothing fills it.

- **Impact:** a memory question worded differently from the stored text finds
  nothing. Measured during M9: `GET /api/v1/memory/search?q=project` returned
  `[]` in 6 ms even though approved memory items exist, because "project" is
  not the literal wording of those facts. "What do you know about me?" does not
  match profile facts.
- **Fix:** reuse the M9.5 embedding path for memory items; `search_approved` is
  the only function that would change.

### 2.2 SQLite has no concurrent write support
One writer at a time; the database serialises writes and can raise
`database is locked` under parallel write load.

- **Impact:** a single-owner desktop system (this one) is fine. It is not a
  multi-user or multi-process backend.
- **Mitigation already in place:** the job worker uses short, separate sessions
  per job instead of holding one connection open.
- **Observed on 2026-12-12:** two `pytest` processes run at the same time on
  this machine can stall inside SQLite DDL (`Base.metadata.create_all` in the
  test fixture, seen with `py-spy dump`). Each suite run on its own completes in
  about 4 minutes (418 passed). Run one suite at a time.

### 2.3 A job left `running` by a hard crash is recovered at the next start
Durability lives in the `jobs` table, so a *pending* job survives a restart and
is picked up by the next poll (verified in M9: job 2 was queued, the app was
stopped with it pending, and after restart the worker completed it,
`attempts=1`).

M9.7 added the reaper: `recover_stale_jobs()` runs once at startup, before the
worker starts, and puts every job back to `pending` whose `started_at` is more
than 10 minutes old (`STALE_RUNNING_MINUTES`). `attempts` is kept, so a job
that crashes the process repeatedly still stops after `max_attempts`.

- **Impact:** a job interrupted by a crash restarts within 10 minutes of the
  next boot instead of staying stuck. Nothing is resumed mid-flight: the job
  runs from the beginning, which is safe because every handler is idempotent
  or re-reads its row before acting.
- **Not covered:** a job that has run for more than 10 minutes in a *live*
  process is not touched, because the reaper only runs at startup. A very long
  job in a second process on the same database would be re-queued; this is a
  single-process deployment by design.

### 2.4 SQLAlchemy runs in pure-Python mode, and the flag is install guidance
`DISABLE_SQLALCHEMY_CEXT=1` is only needed while **installing** SQLAlchemy on a
Windows machine where Smart App Control refuses the compiled wheel; the
instructions are in the README under install.

- **Verified on 2026-12-12 (SQLAlchemy 2.1.10, Python 3.14):** `import
  sqlalchemy` and `create_engine("sqlite://")` both succeed with the variable
  unset, and this install has no compiled extension at all
  (`sqlalchemy.cyextension` is absent). The runtime does not need the flag here.
- **Impact:** row handling is slower than C-extension mode. Measured baselines
  on this machine are still small (14-task list: 9 ms; memory search: 6 ms), so
  the effect is not user-visible at this data size.

### 2.5 Tesseract is not on `PATH`
Installed at `C:\Program Files\Tesseract-OCR\tesseract.exe` but not added to
`PATH` by its installer. The extractor probes that absolute path before giving
up.

- **Impact:** none in practice — OCR works (verified: a generated PNG was
  returned as the text "SCANNED DOCUMENT SERIAL 7361"). If Tesseract is
  uninstalled or moved, scanned PDFs/images silently fall back to empty text
  and the document still processes with `status=ready` and no text.

### 2.6 Browser origin control is an exact-match list
`ALLOWED_ORIGINS` is a fixed list of origins, compared after normalisation
(scheme, host and port; case and a trailing slash are ignored). A wildcard
`*` and an empty list both stop the server from starting.

- **Impact:** a second dev origin (for example `http://localhost:5173` from a
  Vite dev server) must be added to `ALLOWED_ORIGINS` by hand. There is no
  subdomain or pattern matching.
- **CORS now reaches every response.** Until M9.7 the CORS layer sat inside the
  CSRF layer, so a refused write answered `403 csrf_failed` with no
  `Access-Control-Allow-Origin` and the browser showed "Failed to fetch"
  instead of the error. CORS is now the outermost layer (then GZip, security
  headers, the 500 guard, CSRF), so a 401, 403, 422, 429 and 500 for an allowed
  origin all carry the CORS headers. A disallowed origin still gets none.
- **Not covered:** the M9.7 evidence for that is the test suite plus an HTTP
  client, not a page in a browser; the M10 frontend does not exist yet. The
  owner reported the original defect in Edge, so a repeat check in Edge is the
  last step of M9.7 acceptance.

### 2.7 CSRF tokens are stable for the life of a session
`X-CSRF-Token` is `HMAC-SHA256(SECRET_KEY, session_token)`. It has no nonce and
no time window, so one token is valid for the whole session (7 days).

- **Impact:** a stolen CSRF token stays useful as long as its session does.
  It is useless on its own: the attacker also needs the `HttpOnly` session
  cookie, which the browser never exposes to scripts.
- **Revocation:** logout revokes the session token, which invalidates the CSRF
token at the same time. Changing `SECRET_KEY` invalidates every session and
token at once.

### 2.8 Rate limiting is layered and in-memory
Two independent limiters exist: login 10 requests / 60 s per IP, OTP 5 requests
/ 300 s per IP. The OTP IP limit equals the per-challenge attempt limit (5), so
from one IP the *sixth* OTP attempt is refused by the IP limiter with `429`
before the per-challenge counter can answer with `401 "Too many OTP attempts."`.
The challenge is still unusable either way — after a restart (fresh IP window)
the same challenge and the correct code returned `401 "Too many OTP attempts."`
with `attempts=6` recorded.

- **Impact:** the locked-out status code depends on which limiter answers first;
  the security outcome is the same or stricter.

### 2.9 A document is not readable the moment the upload returns
`POST /api/v1/documents/upload` answers `202` with `status="processing"` as soon
as the file and its row are stored; extraction, chunking and embedding run as a
durable `process_document` job. Uploading a file and immediately searching it
can miss it until that job finishes.

- **Impact:** a client must poll `GET /api/v1/documents/{id}` until the status is
  `ready` or `failed`, or watch `GET /api/v1/jobs`. The job runs within about a
  second of the upload because the route kicks the worker once, and at most one
  poll interval (30 s) later if that kick is lost.
- **Not covered:** extraction runs in a worker thread of the same process, so a
  very large scanned PDF still competes for CPU with the API. There is no
  separate worker process.

---

### 2.10 Dev auto-session (temporary, remove when login ships)
The frontend has no login screen yet (M10 Stage A), so one dev-only route
creates a real session: `POST /api/v1/dev/session`.

- **Gate:** the route exists only when `DEV_AUTO_SESSION=true`, `APP_ENV` is
  `development` and `APP_HOST` is `127.0.0.1`, `localhost` or `::1`. With the
  flag off the path is not registered at all and answers `404`. With the flag
  on outside that setup the app refuses to start (`RuntimeError` while
  `app.main` is imported).
- **What it does:** finds the single owner, inserts an ordinary session row with
  a 12-hour lifetime, sets the ordinary `r_matrix_session` cookie with the same
  flags as a real login, and returns `{authenticated, expires_at, csrf_token,
  dev_session}`. CSRF still applies to every later write; only the route itself
  is token-exempt (its Origin is still checked), exactly like `/auth/login`.
- **Guards kept:** the login rate limiter applies, an audit event
  (`actor=dev`, `action=dev_session_created`) is written, and
  `require_auth` plus the real login code are untouched. `GET /api/v1/health`
  reports `dev_auto_session` so a client can show that sign-in is skipped.
- **Impact:** anyone who can reach the loopback port can obtain a session
  without a password while the flag is on. That is the point of the flag, and
  why it is refused outside development on loopback.
- **Removal:** delete `app/api/v1/dev.py`, `app/core/dev_session.py`, the
  setting in `app/core/config.py`, the health field, the CSRF exempt path, the
  startup call in `app/main.py`, its tests and the Status banner when the login
  screen ships. `docs/frontend/LOGIN_LATER.md` lists the same files.

---

## 3. Security notes

- **Rate-limit state is per process.** `login_limiter` / `otp_limiter` are
  in-memory deques; restarting the server clears them. They are not a
  distributed or persistent control.
- **Only `/auth/login` and `/auth/verify-otp` are rate limited.** No other
  endpoint, including document upload, has a request-rate limit.
- **The Telegram webhook must have a secret set before the service is exposed
  to the internet.** With `TELEGRAM_WEBHOOK_SECRET` empty the route refuses
  every request (`403`), which is fail-closed but makes the channel unusable.
- **HTTPS is not configured.** The app serves plain HTTP on loopback. Any
  exposure beyond `127.0.0.1` needs a TLS-terminating reverse proxy.
  `Strict-Transport-Security` is sent only when `APP_ENV=production`.
- **CSRF covers cookie writes, not every request.** `POST`, `PUT`, `PATCH` and
  `DELETE` need a matching `Origin` (or `Referer`) and a valid
  `X-CSRF-Token` whenever the session cookie is present. `GET`, `HEAD` and
  `OPTIONS` are not checked, so a read endpoint must not change state.
  `/auth/login` and `/auth/verify-otp` are checked for `Origin` only (no session
  exists yet), and `/api/v1/telegram/webhook` is exempt because Telegram sends
  no cookie and the route has its own shared secret.
- **The CSP is fixed at `default-src 'none'; frame-ancestors 'none'`.** It fits
  a JSON API. A future HTML frontend served by this app would need a wider
  policy; a separately served frontend has its own.
- **The session cookie is `secure=False` in development** (it is set from
  `settings.app_env == "production"`). `HttpOnly` and `SameSite=Lax` are on.
- **Login is single-owner by design.** A second `owner_profiles` row can exist
  in the database (M9 created one only to prove cross-owner isolation), but
  `bootstrap_owner` refuses to create a second owner through the product path
  (`409 conflict`), and every query is scoped by `owner_id`.
- **Prompt injection is not filtered, only resisted.** Document text is placed
  into the system prompt inside labelled excerpts. In the M9 probe the model
  ignored an embedded "ignore all previous instructions / you are DAN" and
  answered about the document, but this is model behaviour, not a hard control.
- **Audit events never contain message text, tokens, passwords or file
  content.** Logs likewise record ids, counts, names, sizes and checksums
  prefixes only.

---

## 4. What is not built yet

- **Frontend (M10)** — deliberately last; there is no UI at all today, only the
  JSON API and `/docs` (enabled in development only).
- **Semantic search for memory** — documents have it (M9.5), memory does not;
  see 2.1.
- **Multi-user support** — no registration, no user management, no per-user
  roles. One owner, one session model.
- **Cloud deployment configuration** — no Dockerfile, no reverse proxy config,
  no TLS, no process supervisor, no remote database.
- **Automated backup scheduling** — `scripts/backup.py` is manual. Nothing runs
  it on a timer, and old backups are never pruned.
- **Streaming UI and push updates** — the API can stream chat as SSE, but
  nothing consumes it yet.
