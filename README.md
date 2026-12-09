# R-Matrix-Personal-AI-Command-Center

One central AI that connects your documents, conversations, projects, local models, cloud AI and automations.

> R Matrix Personal AI Command Center
> Private, owner-controlled personal AI command center.  
> One Intelligence. Your Entire Digital World.

## Prerequisites

- Python 3.11 or higher
- Git
- Ollama (for local AI — install from https://ollama.com)

## Setup (Windows PowerShell)

1. Clone the repository  
   `git clone <repo-url>`  
   `cd r-matrix-personal-ai-command-center`

2. Enter the backend directory  
   `cd backend`

3. Create and activate a virtual environment  
   `python -m venv .venv`  
   `.venv\Scripts\Activate.ps1`

4. Install dependencies  
   `pip install -e ".[dev]"`

   > **NOTE — Windows Smart App Control:** If SQLAlchemy fails to import with a DLL error, reinstall it pure-Python:
   > `set DISABLE_SQLALCHEMY_CEXT=1 && pip install --no-binary sqlalchemy --no-deps --force-reinstall "sqlalchemy[asyncio]>=2"`
   > This is a one-time fix for machines with Smart App Control enforced.

5. Create your environment file  
   `copy ..\env.example .\.env`  
   Open `.env` and fill in SECRET_KEY and DATABASE_URL at minimum.

6. Start the server  
   `uvicorn app.main:app --reload --host 127.0.0.1 --port 8000`

7. Verify  
   Open http://127.0.0.1:8000/health — expect `{"status":"ok",...}`

## What is not built yet

All modules below are INCOMPLETE. This is M0 — skeleton only.

- Authentication & sessions
- Database schema and migrations
- AI chat and Ollama integration
- Memory system
- Document vault and OCR
- Web research
- Agents and automation
- Projects and tasks
- Telegram remote access
- Email reminders
- Frontend (deliberately last)

## Development rules

- Never commit .env, database files, uploaded documents or secrets
- Never claim a feature is done without end-to-end evidence
- Never push or commit without explicit approval
- Use honest status: VERIFIED / IMPLEMENTED / BLOCKED / INCOMPLETE / FAILED
- Backend and all workflows must be stable before frontend begins
