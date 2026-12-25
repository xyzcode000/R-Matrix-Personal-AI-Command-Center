# ✦ R MATRIX — PERSONAL AI COMMAND CENTER

<p align="center">
  <img src="https://readme-typing-svg.demolab.com?font=Cormorant+Garamond&weight=600&size=32&pause=1000&color=C9B183&center=true&vCenter=true&width=850&lines=One+Intelligence.+Your+Entire+Workspace.;A+Personal+AI+Command+Center.;Private.+Intelligent.+Connected." alt="R Matrix animated heading" />
</p>

<p align="center">
  <strong>Your workspace. Your intelligence. Your control.</strong>
</p>

<p align="center">
  <a href="https://github.com/xyzcode000">
    <img src="https://img.shields.io/badge/BUILT%20BY-xyzcode-C9B183?style=for-the-badge&labelColor=0A0A0F" />
  </a>
  <img src="https://img.shields.io/badge/PROJECT-R%20MATRIX-0A0A0F?style=for-the-badge&labelColor=C9B183" />
  <img src="https://img.shields.io/badge/VERSION-2.0-C9B183?style=for-the-badge&labelColor=0A0A0F" />
  <img src="https://img.shields.io/badge/STATUS-ACTIVE-C9B183?style=for-the-badge&labelColor=0A0A0F" />
</p>

---

## ◈ INTRODUCTION

**R Matrix** is a personal AI command center designed to bring intelligent assistance, document intelligence, memory, project management and workspace operations into one unified environment.

Instead of switching between disconnected tools, R Matrix creates a central workspace where AI conversations, documents, tasks and personal workflows can work together.

It combines a modern web interface with a Python backend and AI-powered capabilities, with an emphasis on privacy, workspace isolation and owner control.

The Complete User Manual (PDF) and Project Brochure are available in the r-matrix/docs/ directory.
Refer to these documents for a complete walkthrough of R Matrix, its features, architecture, and usage.
---

## ◈ THE EXPERIENCE

<p align="center">
  <img src="https://media.giphy.com/media/26tn33aiTi1jkl6H6/giphy.gif" width="1" height="1" alt="" />
</p>

<p align="center">
  <em>One command center. Multiple capabilities. One connected workspace.</em>
</p>

### Seven destinations. One command center.

| No. | Module | What it does |
|:---:|---|---|
| 01 | **Documents** | Document vault, viewing and document intelligence |
| 02 | **AI Chat** | Persistent AI conversations with document context |
| 03 | **Memory** | Workspace-specific memory management |
| 04 | **Work** | Project and task organisation |
| 05 | **Automation** | Future workflow automation capabilities |
| 06 | **Command Center** | Workspace overview and system controls |
| 07 | **Remote Access** | Future remote-access capabilities |

### 01 — Documents

A central place to manage and interact with documents.

- Upload and view supported documents.
- Replace files and update document information.
- Publish or unpublish documents.
- Delete individual or multiple documents.
- Ask questions using available document context.

### 02 — AI Chat

An AI conversation environment integrated into the R Matrix workspace.

- Persistent conversations.
- AI-powered assistance.
- Document-aware question answering.
- Workspace-specific conversation history.
- Configurable AI provider integration.

### 03 — Memory

A dedicated memory environment designed around workspace isolation.

- Review available memory.
- Manage memory items through available controls.
- Keep workspace memory separated.

### 04 — Work

A workspace for organising projects and tasks.

- Project organisation.
- Task management.
- Progress tracking through available workspace controls.

### 05 — Automation

A planned destination for intelligent workflows and automated operations.

**Status: Coming Soon**

### 06 — Command Center

A central overview of workspace information and available administrative controls.

### 07 — Remote Access

A planned interface for accessing R Matrix remotely.

**Status: Coming Soon**

---

## ◈ ARCHITECTURE

R Matrix follows a separated frontend and backend architecture.

```text
                  R MATRIX
                     │
          ┌──────────┴──────────┐
          │                     │
      FRONTEND               BACKEND
          │                     │
      Next.js                FastAPI
      React                  Python
      TypeScript             REST API
          │                     │
          └──────────┬──────────┘
                     │
              DATA & SERVICES
                     │
          ┌──────────┼──────────┐
          │          │          │
       Database     AI       Documents
       SQLite      Ollama     Processing
          │          │          │
          └──────────┴──────────┘
                     │
              R MATRIX WORKSPACE
```

### Technology stack

<p align="center">
  <img src="https://skillicons.dev/icons?i=python,fastapi,nextjs,react,typescript,sqlite,postgres,git,github,docker" />
</p>

| Layer | Technologies |
|---|---|
| Backend | Python, FastAPI |
| Frontend | Next.js, React, TypeScript |
| Database | SQLite, SQLAlchemy |
| Migrations | Alembic |
| AI | Ollama, configurable AI provider |
| Document processing | Parsing and OCR |
| Development | Git, GitHub, Node.js, Python |

---

## ◈ PRIVACY & CONTROL

R Matrix is designed around workspace isolation and controlled access.

- Guest, registered member and owner account types.
- Separate workspace data.
- Documents private by default.
- Owner-controlled document publishing and management.
- Role-aware administrative permissions.
- Environment-based configuration for sensitive credentials.

**The goal is simple: your workspace should remain under your control.**

---

## ◈ GETTING STARTED

### Requirements

- Python 3.11+
- Node.js and npm
- Git
- An AI provider configured for AI Chat
- Ollama if using the local AI configuration

### 1. Clone the repository

```bash
git clone https://github.com/xyzcode000/R-Matrix-Personal-AI-Command-Center.git

cd R-Matrix-Personal-AI-Command-Center
```

### 2. Start the backend

Open a terminal:

```powershell
cd backend

.\.venv\Scripts\Activate.ps1

python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Start the frontend

Open another terminal:

```powershell
cd frontend

npm install

npm run dev
```

### 4. Open R Matrix

```text
http://localhost:3000
```

> Configure the required environment variables before starting the application. Follow the repository's `.env.example` and current setup instructions. Never publish your real `.env` file or credentials.

---

## ◈ PROJECT PRINCIPLES

| Principle | Meaning |
|---|---|
| Privacy | Keep private workspace data protected |
| Ownership | Preserve owner control over administration |
| Isolation | Separate workspace data |
| Intelligence | Bring AI assistance into everyday workflows |
| Simplicity | One central interface for multiple capabilities |

---

## ◈ PROJECT DOCUMENTATION

Explore the repository's [`docs` directory](https://github.com/xyzcode000/R-Matrix-Personal-AI-Command-Center/tree/main/docs) for project documentation and supporting resources.

---

## ◈ DEVELOPER

<p align="center">
  <strong>xyzcode</strong>
  <br/>
  Developer · AI Engineering · Backend Systems · Automation
</p>

<p align="center">
  <a href="https://github.com/xyzcode000">
    <img src="https://img.shields.io/badge/GitHub-xyzcode000-C9B183?style=for-the-badge&logo=github&logoColor=white&labelColor=0A0A0F" />
  </a>
  <a href="https://xyzcode000.xyz">
    <img src="https://img.shields.io/badge/Portfolio-Visit%20Website-C9B183?style=for-the-badge&logo=googlechrome&logoColor=white&labelColor=0A0A0F" />
  </a>
</p>

---

<p align="center">
  <strong>R MATRIX</strong>
  <br/>
  <em>One intelligence. Your entire digital workspace.</em>
  <br/><br/>
  <sub>Designed and developed by xyzcode · 2026</sub>
</p>
