# R Matrix frontend: progress

Read `docs/frontend/SPEC.md` first. Continue at the first stage that is not
VERIFIED. Do not redo a finished stage.

| Stage | Status | Date | Commit | Notes |
|---|---|---|---|---|
| A. Backend dev session + OpenAPI export | VERIFIED | 2026-12-14 | `Frontend stage A` (hash recorded in the Stage B commit) | 436 backend tests pass; live HTTP checks against a real server pass; `backend/openapi.json` is deterministic (48 paths, 61 operations). |
| B. Foundation | — | — | — | Not started. |
| C. Documents | — | — | — | Not started. |
| D. Chat | — | — | — | Not started. |
| E. Memory and Work | — | — | — | Not started. |
| F. Dashboard and Status | — | — | — | Not started. |
| G. Landing | — | — | — | Not started. |
| H. Hardening | — | — | — | Not started. |

## Backend fixes made before Stage A

`Backend fix: clean worker shutdown` (`98d173e`) — the app's shutdown could hang
forever when a `process_document` job was in flight. `JobWorker.stop()` became
async: it stops scheduling, lets a running kick poll finish (bounded to 5 s),
then cancels. The app also disposes the database engine on shutdown. Regression
test: `backend/tests/integration/test_shutdown.py` (20 start/stop rounds with a
job in flight, each shutdown under 5 s). `faulthandler_timeout = 120` was added
to the pytest settings so a future hang dumps stacks instead of stalling.

## Stage A notes

- `POST /api/v1/dev/session` is registered only when `DEV_AUTO_SESSION=true`,
  `APP_ENV=development` and `APP_HOST` is loopback. With the flag off the route
  does not exist (404). Outside that setup the app refuses to start.
- The dev session sets the ordinary `r_matrix_session` cookie (12 hours) and
  returns `{authenticated, expires_at, csrf_token, dev_session}`. It writes an
  audit event (`actor=dev`, `action=dev_session_created`) and uses the login rate
  limiter. `require_auth` and the login code are untouched.
- `GET /api/v1/health` now reports `dev_auto_session`.
- `tests/conftest.py` forces `DEV_AUTO_SESSION=false`, so a developer's `.env`
  cannot put an unauthenticated route into every test app.
- **Known gap:** `backend/openapi.json` is exported with the flag off, which is
  the shipped default, so it has no `POST /api/v1/dev/session` path. The
  frontend declares that one response type by hand; it disappears with the login
  screen. Everything else comes from the generated types.
- The repository database had no tables and no owner account. `alembic upgrade
  head` was run and one owner was created with `scripts/bootstrap_owner.py`; the
  generated password is in `C:/dev/_probe/owner_credentials.txt`, outside the
  repo, and is not printed anywhere.

## Open issues and environment notes

- **Warm the local model before a suite run.** `tests/integration/test_memory.py::test_chat_turn_leaves_pending_endpoint_usable`
  calls the real model. With a cold `llama3` the first generate took over
  120 s and the test failed with 503. One preload fixes it:
  `curl -s http://127.0.0.1:11434/api/generate -d '{"model":"llama3","prompt":"Say OK.","stream":false,"options":{"num_predict":4}}'`
  (11 s cold, then generation is fast).
- Full suite command: `cd backend && TELEGRAM_BOT_TOKEN="" TELEGRAM_OWNER_CHAT_ID="" TELEGRAM_OWNER_USER_ID="" .venv/Scripts/python.exe -m pytest -q -p no:cacheprovider`
  (about 6.5 minutes; 436 tests).
- `frontend/public` is a tracked empty file that is deleted in the working tree
  and replaced by a folder holding `portrait-source.png.png` (the owner's
  portrait, 2973x1672). The deletion is left out of every commit until Stage B
  needs the folder; Stage G uses the image.
