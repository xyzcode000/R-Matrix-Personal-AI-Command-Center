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







<div align="center">

# ◈ R MATRIX
### PERSONAL AI COMMAND CENTER

**One intelligence. Multiple capabilities. Complete control.**

A private, modular AI command center designed to understand your context,
manage your knowledge, coordinate intelligent agents, and bring your
digital workflow into one unified environment.

<br/>

<img src="https://img.shields.io/badge/STATUS-IN_DEVELOPMENT-B18A5A?style=for-the-badge&labelColor=151513" />
<img src="https://img.shields.io/badge/AI-AGENTIC_SYSTEM-D5BE96?style=for-the-badge&labelColor=151513" />
<img src="https://img.shields.io/badge/ARCHITECTURE-MODULAR-B18A5A?style=for-the-badge&labelColor=151513" />
<img src="https://img.shields.io/badge/ACCESS-PRIVATE-151513?style=for-the-badge&labelColor=D5BE96" />

<br/><br/>

*Not just another chatbot. A personal intelligence infrastructure.*

</div>

---

## ◈ The Vision

Most AI tools start a conversation, provide an answer, and forget the context.

**R Matrix is built around a different idea.**

What if your AI could understand your projects, remember important decisions, investigate information across the web, work with your documents, coordinate specialized agents, and maintain continuity between sessions?

R Matrix Personal AI Command Center is an attempt to build that system.

It brings together conversational intelligence, persistent memory, document understanding, web research, task orchestration, and personal workflow management under one private environment.

The goal is simple:

> Build an AI system that doesn't just respond to instructions — it understands the environment in which those instructions exist.

## ◈ Core Capabilities

<table>
<tr>
<td width="50%">

### ◉ Personal AI Assistant
- Context-aware conversations
- Local AI model integration
- Persistent interaction history
- Project-aware assistance

</td>
<td width="50%">

### ◈ Intelligent Memory
- Persistent knowledge storage
- User preferences and context
- Memory confidence and importance
- Approval-based memory updates

</td>
</tr>
<tr>
<td width="50%">

### ◎ Agent Orchestration
- Specialized AI agents
- Capability-based routing
- Sequential and parallel execution
- Task lifecycle tracking

</td>
<td width="50%">

### ⌕ Web Intelligence
- Live web research
- Search result extraction
- Source-aware research output
- Secure URL validation

</td>
</tr>
<tr>
<td width="50%">

### ▤ Document Intelligence
- Document upload and storage
- OCR-based text extraction
- Document-aware AI queries
- Knowledge retrieval

</td>
<td width="50%">

### ⛨ Security & Access
- Owner-based authentication
- Secure password hashing
- Session management
- Protected API endpoints
- CSRF protection

</td>
</tr>
</table>

## ◈ System Architecture

R Matrix follows a modular architecture that separates the user interface, backend intelligence, and specialized capabilities.

```mermaid
flowchart TB
    U["USER"] --> UI["NEXT.JS COMMAND CENTER"]

    UI --> API["FASTAPI BACKEND"]

    API --> AUTH["AUTHENTICATION & ACCESS"]
    API --> CHAT["AI CONVERSATION ENGINE"]

    CHAT --> MEM["PERSISTENT MEMORY"]
    CHAT --> ORCH["AGENT ORCHESTRATOR"]
    CHAT --> WEB["WEB INTELLIGENCE"]
    CHAT --> DOC["DOCUMENT INTELLIGENCE"]

    ORCH --> A1["RESEARCH AGENT"]
    ORCH --> A2["DOCUMENT AGENT"]
    ORCH --> A3["CODING AGENT"]
    ORCH --> A4["PLANNING AGENT"]
    ORCH --> A5["MEMORY AGENT"]

    MEM --> DB["PERSISTENT DATABASE"]
    ORCH --> DB
    DOC --> DB
```

### Technology Stack

| Layer | Technology |
|---|---|
| Frontend | Next.js, React, TypeScript |
| Backend | Python, FastAPI |
| Database | SQLite |
| AI Runtime | Ollama |
| Local AI Model | Llama 3 |
| Web Research | Tavily integration |
| Authentication | JWT, secure sessions, CSRF |
| Document Processing | OCR, text extraction |
| Testing | Pytest, frontend build and lint checks |

*The stack may evolve as the architecture matures.*

## ◈ The Agent Ecosystem

R Matrix is designed to move beyond a single general-purpose assistant.

Its orchestration layer introduces specialized agents with distinct capabilities.

| Agent | Responsibility |
|---|---|
| Research Agent | Investigates questions and gathers external information |
| Document Intelligence Agent | Understands uploaded documents and extracts knowledge |
| Coding Assistant | Helps with programming and technical problem-solving |
| Planning Agent | Organizes projects, tasks, and priorities |
| Memory Agent | Manages persistent knowledge and memory operations |

The orchestrator determines which capabilities are appropriate for a task, tracks execution, and maintains task state.

**The objective is controlled collaboration, not unrestricted autonomy.**

## ◈ Memory Architecture

Memory is one of the foundations of R Matrix.

The system is intended to maintain useful context across conversations and application restarts.

Memory operations are designed around:

- **Persistence:** Information survives application restarts.
- **Relevance:** Importance and confidence influence retrieval.
- **Traceability:** Memory records retain their source context.
- **Control:** Proposed memory changes can require user approval.
- **Lifecycle:** Information can be reviewed, updated, expired, or deleted.

The long-term direction is a knowledge system that connects conversations, projects, decisions, and documents.

## ◈ Security Philosophy

A personal AI command center should remain under the user's control.

Security is therefore treated as an architectural requirement rather than an optional feature.

Current security direction includes:

- Owner-based access control.
- Secure password hashing.
- Signed authentication tokens.
- Database-backed revocable sessions.
- HttpOnly authentication cookies.
- CSRF protection for sensitive mutations.
- Server-side handling of API credentials.
- Restricted external URL extraction.
- Approval boundaries for consequential operations.

**Important:** This project is under active development. It is not yet advertised as production-ready or suitable for unrestricted public deployment.

## ◈ Project Structure

The repository is organized around two primary applications:

```text
R-Matrix-Personal-AI-Command-Center/
│
├── backend/
│   ├── app/
│   │   ├── auth/
│   │   ├── research/
│   │   ├── agents/
│   │   ├── memory/
│   │   ├── documents/
│   │   ├── control_plane/
│   │   └── main.py
│   │
│   ├── tests/
│   ├── .env.example
│   └── requirements.txt
│
├── frontend/
│   ├── app/
│   ├── components/
│   ├── lib/
│   ├── public/
│   └── package.json
│
├── docs/
│
├── .gitignore
└── README.md
```

*Illustrative architecture — update the tree to match the actual repository as implementation evolves.*

## ◈ Getting Started

### Prerequisites

- Python 3.11+
- Node.js 20+
- npm
- Ollama
- Git

### 1. Clone the repository

```bash
git clone https://github.com/YOUR_USERNAME/YOUR_REPOSITORY.git

cd R-Matrix-Personal-AI-Command-Center
```

### 2. Backend setup

```powershell
cd backend

python -m venv .venv

.\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
```

Create your local `.env` using `.env.example`.

Configure the required environment variables, including your private authentication secret and any external provider keys.

Never commit `.env` or expose credentials.

### 3. Initialize the owner account

After configuring the environment, run:

```powershell
python -m app.bootstrap_owner
```

This is a one-time setup operation. Do not rerun it if an owner account already exists.

### 4. Start the backend

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Backend API:

`http://127.0.0.1:8000`

API documentation (when enabled):

`http://127.0.0.1:8000/docs`

### 5. Start the frontend

Open another terminal:

```powershell
cd frontend

npm install

npm run dev
```

Frontend:

`http://localhost:3000`

### 6. Configure local AI

Install Ollama and pull the configured model:

```bash
ollama pull llama3:latest
```

Ensure the Ollama service is running before using local model features.

## ◈ Development Roadmap

R Matrix is being developed incrementally, with an emphasis on reliability and controlled integration.

- [x] Core FastAPI backend foundation
- [x] Owner authentication foundation
- [x] Secure session and access-control improvements
- [x] Web research service foundation
- [x] Agent orchestration foundation
- [x] Persistent memory management foundation
- [x] Document intelligence foundation
- [ ] Integrate and verify all feature branches
- [ ] Unified conversational orchestration
- [ ] Complete end-to-end workflow testing
- [ ] Advanced knowledge retrieval and RAG
- [ ] Semantic memory search
- [ ] Improved agent collaboration
- [ ] Reliability, observability, and performance hardening
- [ ] Production deployment preparation

*Checkmarks represent implemented foundations, not a claim that every feature is fully integrated or production-verified.*

## ◈ Design Philosophy

R Matrix is designed as a focused, private digital workspace.

Its visual language follows an **Obsidian & Bronze** direction:

- Deep charcoal and stone surfaces.
- Warm ivory typography.
- Antique bronze accents.
- Restrained motion and transitions.
- Minimal, purposeful interface elements.
- Clear information hierarchy.

The interface should feel like an intelligent command environment — not a generic chatbot dashboard.

## ◈ Guiding Principles

| Principle | Meaning |
|---|---|
| Privacy First | Personal information remains under user control |
| Modular by Design | Capabilities evolve independently |
| Context Over Conversation | Preserve useful knowledge beyond individual chats |
| Controlled Autonomy | Agents operate within explicit permissions |
| Reliability Before Complexity | Verify foundations before adding more features |
| Human Approval | Consequential actions remain under user control |

## ◈ Project Status

R Matrix is an independently developed personal AI infrastructure project.

It is actively evolving through architectural improvements, integration testing, and new intelligence capabilities.

The current focus is bringing authentication, research, orchestration, memory, and document intelligence together into one reliable system.

## ◈ Contributing

This project is currently developed as a personal engineering initiative.

Suggestions, architecture discussions, and constructive feedback are welcome.

For major changes, please discuss the intended architecture before submitting substantial modifications.

## ◈ The Builder

<div align="center">

### RAHIL WANKHEDE

**Full Stack Developer · AI & Automation Enthusiast · Open Source Learner**

Building intelligent systems through experimentation, engineering, and continuous improvement.

<br/>

[GitHub](https://github.com/xyzcode000) · [Portfolio](https://xyzcode000.xyz)

</div>

---

<div align="center">

### R MATRIX

*Think. Understand. Remember. Execute.*

**Built with curiosity. Engineered with purpose.**

<sub>© 2026 R Matrix Personal AI Command Center</sub>

</div>

