# R Matrix frontend: progress

Read `docs/frontend/SPEC.md` first. Continue at the first stage that is not
VERIFIED. Do not redo a finished stage.

| Stage | Status | Date | Commit | Notes |
|---|---|---|---|---|
| A. Backend dev session + OpenAPI export | VERIFIED | 2026-12-14 | `41beb4f` | 436 backend tests pass; live HTTP checks against a real server pass; `backend/openapi.json` is deterministic (48 paths, 61 operations). |
| B. Foundation | VERIFIED | 2026-12-14 | `caf0d63` | Build, typecheck, lint and 44 unit tests pass; 5 e2e checks pass in the system Edge against a real backend; reactCompiler kept (build and tests pass). |
| C. Documents | VERIFIED | 2026-12-14 | `02fadab` | Typecheck, lint, build and 50 unit tests pass; e2e checks pass in Edge against a real backend and the real local model (upload to Ready, ask with a citation that opens the viewer at the cited page, select and delete two documents with a 404 check, scope and `/` shortcut). The OCR scan path is VERIFIED on 2026-12-15: a generated PNG is read by the real Tesseract binary, the row shows the Scanned chip and the answer shows the scan banner (see Stage D notes). |
| D. Chat | VERIFIED | 2026-12-15 | `Frontend stage D` | Typecheck, lint, build, 50 unit tests and 13 e2e checks pass (5 smoke, 5 documents including OCR scan, 3 chat: stream grows token by token and is saved, Stop, select and delete two chats with a 404 check). Screenshots: `chat-1280.png`, `chat-390.png`. |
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

## Stage B notes

- Stack: next 16.5.1, react/react-dom 19.3.1, tailwindcss 4.3.3, motion 15.0.2,
  @tanstack/react-query 5.108.7, playwright-core 1.66.0, plus
  @tanstack/react-virtual, lucide-react, react-markdown + remark-gfm, vitest
  5.1.2, openapi-typescript 7.13.0, @axe-core/playwright 4.14.1. The lockfile is
  committed. `babel-plugin-react-compiler` 1.0.0 is the only extra dev package,
  needed for `reactCompiler: true`.
- **Contrast measured** (WCAG 2.1, sRGB): body text 12.28:1 on linen and 13.71:1
  on bone; secondary text (walnut at 68%) 4.95:1 on linen and 5.20:1 on bone;
  clay links 6.76:1 on linen; button label (bone on clay) 7.55:1; text on the
  dark ending 13.71:1 and its secondary text 7.69:1; focus ring 6.76:1 on linen
  and 6.32:1 on dark (needs 3:1). Every pair passes the 4.5:1 floor.
- Fonts are downloaded at build time by `next/font/google` and served from
  `/_next/static/media/*.woff2`; the built CSS has no `googleapis.com` or
  `gstatic.com` URL (only a Turbopack cache artefact and a source map mention
  them, and neither is served).
- `backend/openapi.json` has request schemas only: the routes answer `-> dict`,
  so `src/lib/api/types.ts` holds response types written from the payload
  builders and checked by the e2e tests. This is a spec/openapi discrepancy to
  repeat in the final report.
- The dev-session response type is declared by hand (`DevSessionInfo`), because
  the exported OpenAPI file is generated with the flag off.
- E2E harness: temporary directory, `alembic upgrade head`, a throwaway owner
  with a random password held in the harness process, backend on 8100 (dev
  session on, Telegram empty, `ALLOWED_ORIGINS=http://localhost:3100`), built
  frontend on 3100, system Edge via `playwright-core`. Teardown kills both
  processes and deletes the temporary directory.
- The landing route `/` is a temporary entry page (wordmark, one Enter link);
  Stage G replaces it with the real landing experience. The other five screens
  say they arrive in a later stage, so no link leads to a 404.
- Performance budgets (first-load JS, LCP, CLS) are measured in Stage H with the
  CDP run the spec describes.

## Stage C notes

- The screen is `src/components/documents/*`: ask panel (mode switch, scope,
  in-memory history of the last 10 pairs, Clear), answer view (verification
  line, warnings, scan banner, citation chips), passages view, upload queue
  (XHR progress, one file at a time, inline reasons for refused files), list
  (filter, Select with shift-range, sticky bar, confirm dialog, compact hint),
  and the viewer drawer (pages, extracted text, `<mark>` on the cited snippet,
  suggest memories, retry, delete).
- **Deviations, each with its reason:**
  - The ask call gets a 180 s timeout instead of the 30 s default, because the
    local model can take that long; the server's own model timeout is 120 s and
    answers 503 first, so the client never gives up before the server does.
  - "Find passages" with more than one document selected sends one request per
    document and merges by score: `POST /documents/search` takes a single
    `document_id`, not a list.
  - The filter box filters the loaded rows, because the API has no name filter;
    the count line says how many of the loaded rows match.
  - The scope picker lists the documents that are loaded on this screen.
- **Measured on this machine:** the first `llama3` call after the model has been
  evicted takes about 125 s (past the backend's 120 s limit, so the first ask
  after an upload can answer 503 with "The local model is busy or starting");
  with the model resident the same call takes about 5 s. The 503 path was seen
  in a real run, with its correlation id shown in the error state.
- **Known gap:** there is no original-file preview endpoint, so the viewer shows
  the extracted text only and says so on the page.
- **Scan path (OCR) VERIFIED on 2026-12-15:** Tesseract is installed at
  `C:\Program Files\Tesseract-OCR\tesseract.exe`, which is not on PATH but is
  found by `app.services.documents.extractors.find_tesseract()` (it returns the
  absolute path). The e2e harness generates a PNG with printed text through
  Pillow (`e2e/support/make_scan.py`), uploads it, and sees `Ready`, the
  "Scanned" chip, `has_ocr: true` from the API, the banner "This came from a
  scan. Check the original before relying on it." and "Checked against your
  documents" in the answer. No BLOCKED item remains for OCR.
- Screenshots: `docs/frontend/screenshots/documents-1280.png`,
  `documents-390.png`, `documents-viewer-1280.png` (fictional data).

## Stage D notes

- Chat screen (`src/components/chat/*`, `src/lib/api/chat.ts`,
  `src/lib/chat/hooks.ts`): two panes on desktop (conversation list and
  thread), one pane at a time on phones (list, then thread with "All chats").
  Conversation list is newest first, paginated by 50 with "Show more", Select
  mode with shift-range, sticky bar and confirm dialog (focus on Cancel,
  "Memories that were saved from these chats are kept."), optimistic bulk delete
  with rollback. Thread renders assistant messages through a dynamically
  imported markdown renderer (no raw HTML, links only for http/https with
  `noopener noreferrer`, markdown images suppressed), a Copy button per
  message, IST time on hover or focus. Composer: Enter sends, Shift+Enter new
  line, 32,000 character limit with a counter from 30,000, Send becomes Stop
  while streaming. SSE stream uses the tested `src/lib/sse.ts` parser. Optimistic
  user bubble; "Thinking" with an elapsed-seconds counter after 3 s; stream
  `[ERROR: ...]` or HTTP 503 shows the message in the bubble with Retry and puts
  the user's text back in the box; auto-scroll follows tokens only while at the
  bottom, otherwise "Jump to latest" appears.
- **Deviations, each with its reason:**
  - The backend keeps the default title "New Conversation" (it does not
    auto-title a chat), so the list shows that title as the API sends it.
  - The backend emits each line of a model chunk as its own SSE event, so a
    single newline inside one streamed chunk cannot be told apart from separate
    tokens while streaming. The reply is re-fetched from
    `GET /conversations/{id}/messages` after `[DONE]`, so the saved message
    renders exactly; the streaming bubble appends token text as it arrives.
  - Errors during a stream (including a busy local model) arrive as
    `data: [ERROR: ...]` with HTTP 200, because the backend catches them inside
    the stream. They show the server's message with Retry; a plain HTTP 503 is
    mapped to "The local model is busy or starting. Try again in a moment.".
  - Messages are loaded up to the API maximum (500) with no message pagination
    controls; the spec asks for chat list pagination, not message paging.
  - Stop aborts the request and keeps the partial text in memory with a
    "Stopped" note; it is not saved as an answer.
- E2E checks added in `e2e/chat.test.ts`: create a chat and assert the reply
  text grows across several samples and is saved (API check); Stop aborts and
  Send returns; select two chats, confirm dialog focus and wording, delete and
  check 404 in the API. Screenshots: `chat-1280.png`, `chat-390.png`.
- `docs/frontend/RUN_LOCAL.md` was added and checked by starting the backend on
  8000 and `npm run dev` on 3000, then loading `http://localhost:3000/documents`
  in the system Edge (HTTP 200, title "Documents · R Matrix", ask box and list
  present, signed in through the dev session); both were then stopped.
  `DEV_AUTO_SESSION=true` was added to `backend/.env` (git-ignored) and
  `frontend/.env.local` was created (git-ignored) with `NEXT_PUBLIC_API_BASE`
  and `NEXT_PUBLIC_DEV_AUTO_SESSION=1`. The generated owner password file is
  `C:/dev/_probe/owner_credentials.txt` (outside the repo and outside OneDrive);
  the owner account was not changed.
- `frontend/AGENTS.md` is generated by Next.js 16 (`next dev`/`next build`); it
  is committed with this stage so the tree stays clean.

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
