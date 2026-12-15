# Run R Matrix locally

Use the hostname `localhost` for both ports (not `127.0.0.1`). The session
cookie is host-scoped, and `ALLOWED_ORIGINS` is `http://localhost:3000`.

## 1. Start the backend on port 8000

Open a terminal in the repository root and run:

```
cd C:/dev/r-matrix/backend
.venv/Scripts/python.exe -m uvicorn app.main:app --host localhost --port 8000
```

The backend reads `backend/.env`. Keys it needs for local development (values
are not shown):

| Key | State on this machine | Needed for |
|---|---|---|
| `APP_ENV` | set | dev session gate (must be `development`) |
| `APP_HOST` | set | dev session gate (must be loopback) |
| `APP_PORT` | set | API port |
| `SECRET_KEY` | set | sessions and CSRF |
| `ALLOWED_ORIGINS` | set | CORS for `http://localhost:3000` |
| `DATABASE_URL` | set | SQLite database |
| `FILE_STORAGE_ROOT` | set | uploaded files |
| `OWNER_TIMEZONE` | set | IST display and due times |
| `OLLAMA_BASE_URL` | set | local model |
| `OLLAMA_MODEL` | set | default chat model |
| `DEV_AUTO_SESSION` | set | skips sign-in for local frontend work |
| `EMBEDDING_MODEL` | not set | uses the default `nomic-embed-text` |
| `OLLAMA_WARM_UP_ON_STARTUP` | not set | uses the default (warm up on start) |
| `OLLAMA_CHECK_TIMEOUT_SECONDS` | not set | uses the default 20 s |
| `TELEGRAM_BOT_TOKEN` | set | optional Telegram delivery |
| `TELEGRAM_OWNER_CHAT_ID` | set | optional Telegram delivery |
| `TELEGRAM_OWNER_USER_ID` | not set | optional remote commands |
| `TELEGRAM_WEBHOOK_SECRET` | not set | optional Telegram webhook |
| `TAVILY_API_KEY` | not set | web research (not built) |
| `SMTP_HOST` | not set | email reminders (not built) |
| `SMTP_PORT` | set | email reminders (not built) |
| `SMTP_USER` | not set | email reminders (not built) |
| `SMTP_PASS` | not set | email reminders (not built) |
| `SMTP_SENDER` | not set | email reminders (not built) |
| `REMINDER_EMAIL` | not set | email reminders (not built) |
| `MAX_FILE_SIZE_MB` | set | upload limit (50) |
| `MAX_UPLOAD_PAGES` | set | upload page limit |

`DEV_AUTO_SESSION=true` was added to `backend/.env` for local frontend work. It
is refused unless `APP_ENV=development` and `APP_HOST` is loopback. Delete it
when the login screen ships (`LOGIN_LATER.md`).

## 2. Start the frontend on port 3000

Open a second terminal and run:

```
cd C:/dev/r-matrix/frontend
npm run dev
```

The frontend reads `frontend/.env.local`. Keys it needs (values are not shown):

| Key | State on this machine | Needed for |
|---|---|---|
| `NEXT_PUBLIC_API_BASE` | set | API origin (`http://localhost:8000`) |
| `NEXT_PUBLIC_DEV_AUTO_SESSION` | set | calls the dev session route |

## 3. Open the app

Open this URL in the browser:

```
http://localhost:3000/documents
```

`/documents` is the home screen. The other screens are in the left rail
(desktop) or the bottom tab bar (phone).

## 4. Stop both

Press `Ctrl+C` in each terminal. If a terminal does not stop, close the window
or end the `python` and `node` processes it started.
