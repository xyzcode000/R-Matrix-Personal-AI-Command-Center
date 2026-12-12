<div align="center">

<img width="100%" src="https://capsule-render.vercel.app/api?type=waving&color=0:151513,50:30271D,100:B18A5A&height=220&section=header&text=R%20MATRIX&fontSize=75&fontColor=E8D9C2&fontAlignY=40&desc=PERSONAL%20AI%20COMMAND%20CENTER&descAlignY=62&descSize=18&animation=fadeIn" />

<br/>

<img src="https://img.shields.io/badge/BACKEND-M9.7%20POLISH-B18A5A?style=for-the-badge&labelColor=151513" />
<img src="https://img.shields.io/badge/ACCESS-PRIVATE-151513?style=for-the-badge&labelColor=D5BE96" />
<img src="https://img.shields.io/badge/FRONTEND-NOT%20BUILT-151513?style=for-the-badge&labelColor=B18A5A" />

<br/><br/>

*Private. Owner-controlled. Backend first.*

</div>

---

## What this is

R Matrix is a private, single-owner AI command center that runs on your own
machine. It keeps your documents, conversations, memory, projects and tasks in
one place, and answers with a local model through Ollama.

There is no frontend yet. The product today is a JSON API, its test suite and
its documentation. See [Current status](#current-status) for what actually
works.

## Prerequisites

| Requirement | Why | Check |
|---|---|---|
| Python 3.11 or newer | Backend runtime | `python --version` |
| Git | Clone and history | `git --version` |
| [Ollama](https://ollama.com) with two models | Chat and embeddings | `ollama list` |
| Tesseract OCR (optional) | Text from scanned pages and images | `tesseract --version` |

Pull both models once. Without them the server still starts, chat answers
`503 service_unavailable` and documents stay searchable by keyword only.

```bash
ollama pull llama3
ollama pull nomic-embed-text
```

Tesseract is optional. On Windows the extractor also probes
`C:\Program Files\Tesseract-OCR\tesseract.exe`, so one installed there works
even when it is not on `PATH`.

## Setup

Run every command from the repository root unless a step says otherwise.

**1. Clone**

```bash
git clone <repo-url>
cd r-matrix-personal-ai-command-center
```

**2. Create the virtual environment and install**

```bash
cd backend
python -m venv .venv
```

Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Git Bash:

```bash
source .venv/Scripts/activate
```

Then install the backend and its test tools:

```bash
pip install -e ".[dev]"
```

**3. Create the environment file**

`.env.example` lives at the repository root; the app reads `backend/.env`
because the server runs from `backend/`.

```bash
cd ..
cp .env.example backend/.env
```

Open `backend/.env` and set these keys. They are required:

| Key | Value |
|---|---|
| `SECRET_KEY` | A random string of at least 32 characters. Signs the CSRF token. |
| `DATABASE_URL` | `sqlite:///./data/r_matrix.db` for the default local database. A relative path resolves from `backend/`. |
| `ALLOWED_ORIGINS` | Comma-separated browser origins, for example `http://localhost:3000`. `*` is refused: the server will not start. |

Generate a secret without leaving it in your shell history:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

These keys are optional and off by default: `TELEGRAM_BOT_TOKEN`,
`TELEGRAM_OWNER_CHAT_ID`, `TELEGRAM_OWNER_USER_ID`, `TELEGRAM_WEBHOOK_SECRET`,
`TAVILY_API_KEY`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASS`,
`SMTP_SENDER`, `REMINDER_EMAIL`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`,
`EMBEDDING_MODEL`, `FILE_STORAGE_ROOT`, `MAX_FILE_SIZE_MB`,
`MAX_UPLOAD_PAGES`, `OLLAMA_WARM_UP_ON_STARTUP`.

**4. Create the database schema**

```bash
cd backend
alembic upgrade head
```

**5. Create the owner account**

The password goes into a shell variable, never into a file.

Windows PowerShell:

```powershell
cd ..
$env:OWNER_DISPLAY_NAME = "Your Name"
$env:OWNER_USERNAME = "owner"
$env:OWNER_PASSWORD = "choose-a-strong-password"
python scripts/bootstrap_owner.py
Remove-Item Env:OWNER_PASSWORD
```

Git Bash:

```bash
cd ..
export OWNER_DISPLAY_NAME="Your Name"
export OWNER_USERNAME="owner"
read -rs OWNER_PASSWORD && export OWNER_PASSWORD
python scripts/bootstrap_owner.py
unset OWNER_PASSWORD
```

A variable you export wins over the same key in `.env`, so you can point the
script at a different database for one run. Running it twice is safe: a second
run prints `Owner already exists. Nothing changed.`

**6. Start the server**

```bash
cd backend
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**7. Check it is up**

```bash
curl http://127.0.0.1:8000/health
```

```json
{"status": "ok", "version": "0.1.0", "environment": "development"}
```

`http://127.0.0.1:8000/api/v1/health` adds the database, Ollama and research
configuration state. `http://127.0.0.1:8000/docs` opens the API browser in
development only. There is no route at `/`; it answers `404` by design, so use
`/health`, `/api/v1/health` or `/docs`.

**8. Run the tests**

```bash
cd backend
TELEGRAM_BOT_TOKEN="" TELEGRAM_OWNER_CHAT_ID="" TELEGRAM_OWNER_USER_ID="" pytest -q
```

PowerShell:

```powershell
$env:TELEGRAM_BOT_TOKEN=""; $env:TELEGRAM_OWNER_CHAT_ID=""; $env:TELEGRAM_OWNER_USER_ID=""
pytest -q
```

The three Telegram variables must be empty, or a test could send a real
message. Expect `395 passed` before M9.7 and `418 passed` after it.

<details>
<summary><b>Windows Smart App Control — SQLAlchemy DLL error (install only)</b></summary>

Some Windows machines with Smart App Control turned on refuse the compiled
SQLAlchemy extension. If `pip install` or the first `import sqlalchemy` fails
with a DLL error, install SQLAlchemy's pure-Python build once:

```powershell
$env:DISABLE_SQLALCHEMY_CEXT = "1"
pip install --no-binary sqlalchemy --no-deps --force-reinstall "sqlalchemy[asyncio]>=2"
```

This is an install workaround, not a runtime requirement. Checked on
2026-12-12 with SQLAlchemy 2.1.10 on Python 3.14: `import sqlalchemy` and
`create_engine("sqlite://")` both work with `DISABLE_SQLALCHEMY_CEXT` unset,
and this install contains no compiled extension at all
(`sqlalchemy.cyextension` is absent). Set the variable only if the import
fails.

</details>

## Current status

Every row below was checked against the running system or the test suite. The
status words mean:

| Status | Meaning |
|---|---|
| VERIFIED | Exercised end to end and observed working |
| IMPLEMENTED | Code complete and covered by the suite, not exercised live |
| BLOCKED | Needs a credential or service that is not configured |
| INCOMPLETE | Built, but known not to satisfy its own requirement |

| Milestone | Scope | Status |
|---|---|---|
| M0 | Backend skeleton, typed settings, health endpoints | VERIFIED |
| M1 | Database foundation, migrations, error envelope, logging, CORS, CSRF, security headers | VERIFIED |
| M2 | Login with password + OTP, sessions, lockout, single-owner bootstrap | VERIFIED |
| M3 | Chat with local Ollama, streaming, tool calling, document and memory context | VERIFIED |
| M4 | Persistent memory with approval workflow and candidate extraction | VERIFIED |
| M5 | Document vault: upload, extract, OCR, chunk, cite | VERIFIED |
| M6 | Web research through Tavily | BLOCKED (no `TAVILY_API_KEY`) |
| M7 | Projects, tasks, history, reminders, durable jobs | VERIFIED |
| M8 | Agent orchestration and Telegram remote commands | VERIFIED (code) / BLOCKED (real Telegram delivery) |
| M9 | System hardening: rate limits, audit trail, backup and restore | VERIFIED |
| M9.5 | Smart documents: semantic search, ask with citations, permanent delete | VERIFIED |
| M9.6 | Browser security: per-session CSRF token, explicit origins | VERIFIED |
| M9.7 | Backend polish: CORS on every response, GZip for JSON, document processing off the request path, Ollama busy vs missing, dependency cleanup | VERIFIED |
| M10 | Frontend | INCOMPLETE (not started) |

Detail lives in [docs/operations/FEATURE_INVENTORY.md](docs/operations/FEATURE_INVENTORY.md)
and [docs/operations/KNOWN_LIMITATIONS.md](docs/operations/KNOWN_LIMITATIONS.md).

## Technology

| Layer | Technology |
|---|---|
| Backend | Python 3.11+, FastAPI |
| Database | SQLite through async SQLAlchemy, schema by Alembic |
| Local AI | Ollama (`llama3`, `nomic-embed-text`) |
| Documents | PyMuPDF, python-docx, openpyxl, python-pptx, Tesseract OCR |
| Background work | A durable `jobs` table, polled by an in-process worker |
| Testing | Pytest |
| Frontend | Next.js and React, planned for M10 |

## Development rules

**01. Protect private information.** Never commit `.env`, database files,
uploaded documents, credentials or keys.

**02. Evidence before completion.** No feature is complete without a check that
was run.

**03. Explicit approval.** Never commit, push or run a destructive repository
operation without the owner's approval.

**04. Honest status.** Use only the status words in the table above.

**05. Backend before frontend.** API contracts and security settle first.

**06. No unnecessary complexity.** No duplicate systems or unused dependencies.

**07. Preserve working behaviour.** Every change passes the relevant tests.

## Design language

The future interface follows an **Obsidian & Bronze** direction.

| Obsidian | Stone | Antique Bronze | Champagne |
|:---:|:---:|:---:|:---:|
| `#151513` | `#302D27` | `#B18A5A` | `#D5BE96` |

Minimal, warm, dark and focused. No generic dashboard aesthetic.

---

<div align="center">

### RAHIL WANKHEDE

**Full Stack Developer · AI & Automation Enthusiast**

<a href="https://github.com/xyzcode000">GitHub</a> ·
<a href="https://xyzcode000.xyz">Portfolio</a>

<sub>© 2026 R Matrix Personal AI Command Center</sub>

</div>
