# R Matrix 2.0 — Personal AI Command Center

**One intelligence. Your entire digital workspace.**

R Matrix is a personal AI command center that brings document intelligence, AI conversations, curated memory, project and task management, and workspace controls into one focused interface.

**Built by [xyzcode](https://github.com/xyzcode000).**

<p align="center">
  <a href="docs/R-Matrix-Complete-User-Manual.pdf">📘 <strong>Complete User Manual</strong></a>
  &nbsp; · &nbsp;
  <a href="docs/R-Matrix-Project-Brochure.html">📄 <strong>Project Brochure</strong></a>
</p>

<p align="center">
  <img src="docs/assets/r-matrix-overview.gif" alt="R Matrix animated overview" width="850" />
</p>

> If the animated preview is not yet available, add a real screenshot or recording before publishing this image reference.

---

## Contents

- [Overview](#overview)
- [Features](#features)
- [Accounts and workspaces](#accounts-and-workspaces)
- [Getting started](#getting-started)
- [How to use R Matrix](#how-to-use-r-matrix)
- [Privacy and permissions](#privacy-and-permissions)
- [Technology](#technology)
- [Project documentation](#project-documentation)
- [Current status and limitations](#current-status-and-limitations)
- [Developer](#developer)

## Overview

R Matrix combines the everyday parts of a digital workspace with an AI assistant:

- Work with documents and ask questions grounded in their contents.
- Keep conversations in a persistent AI chat.
- Maintain separate, curated memory for each workspace.
- Organise projects and tasks.
- Review workspace activity and system information from the Command Center.
- Use guest access or create a registered account while the owner retains administrative controls.

The application is designed around clear permissions, isolated workspaces, and transparent system status.

## Features

| Feature | Description | Status |
|---|---|---|
| Documents | Document vault, viewing, publishing and document intelligence | Available; management is owner-only |
| AI Chat | Persistent AI conversations with document context | Available when an AI provider is configured |
| Memory | Workspace-specific memory management | Available |
| Work | Project and task organisation | Available |
| Command Center | Workspace overview and system information | Available; permissions apply |
| Automation | Future automation workflow interface | Coming Soon |
| Remote Access | Future remote-access interface | Coming Soon |

### Documents

- Upload and replace files.
- Update document display names and metadata.
- Publish or unpublish documents.
- Delete individual documents or perform bulk deletion.
- Open available documents and work with their contents.

Documents are private by default. Only the owner can manage the document vault. Other accounts can read documents explicitly published by the owner.

### AI Chat

AI Chat provides persistent conversations inside the active workspace. It uses the configured AI provider and can retrieve document context for document-related questions.

### Memory

Memory is isolated by workspace. A guest or registered member has a separate memory space from the owner's private memory.

### Work

Use Work to organise projects and tasks within the active workspace.

### Command Center

Review the information and controls available to your account. Owner-only administrative actions remain restricted.

### Automation and Remote Access

These sections are marked Coming Soon in the current interface. They should not be considered active user workflows until released.

---

## Accounts and workspaces

R Matrix 2.0 supports three account types:

- **Guest:** Enter without creating login credentials. Guest data is isolated to that guest workspace.
- **Registered member:** Create an account with a username and password. Registration from a guest session preserves the guest workspace's conversations.
- **Owner:** The original owner account, with administrative permissions and the configured authentication flow.

The application identifies the active workspace from the authenticated session.

## Getting started

### Requirements

- Python 3.11 or newer.
- Node.js and npm compatible with the frontend.
- Git.
- An AI provider for AI Chat.
- Ollama for local AI development, if using the local model configuration.

### Local development

R Matrix contains separate backend and frontend applications.

**Backend**

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

**Frontend — open a second terminal**

```powershell
cd frontend
npm install
npm run dev
```

Open:

```text
http://localhost:3000
```

> Verify the environment setup and commands against the current repository before using them. Configure the frontend backend URL and backend allowed origins for your local environment.

### Local AI with Ollama

1. Install and start Ollama.
2. Pull the model configured in the backend environment.
3. Confirm the Ollama base URL and model name.
4. Open AI Chat and send a test message.

Provider credentials must remain in local environment variables. Never commit them.

---

## How to use R Matrix

### 1. Documents

1. Open Documents from the application sidebar.
2. Browse documents available to your workspace.
3. The owner can upload, rename, replace, publish, unpublish or delete documents.
4. Open an available document to inspect its contents.
5. Use document questions or search where available.

**Note:** New documents are private by default. Document management is owner-only.

### 2. AI Chat

1. Open AI Chat.
2. Start or select a conversation.
3. Enter a question and send it.
4. For document questions, refer to the relevant document or its contents.
5. Continue the conversation; history belongs to the active workspace.

### 3. Memory

1. Open Memory.
2. Review the memory items available in the current workspace.
3. Use the available controls to manage the items.
4. Remember that each workspace has separate memory.

### 4. Work

1. Open Work.
2. Navigate to the project and task areas.
3. Create or update records using the interface.
4. Keep task statuses and due dates current.

### 5. Command Center

1. Open Command Center.
2. Review the information available to your account.
3. Use owner-only administrative controls only from the owner account.

### 6. Automation and Remote Access

These sections are marked Coming Soon in the current interface.

---

## Privacy and permissions

R Matrix uses workspace isolation and role-aware access:

- Guest, member and owner data are scoped to their workspaces.
- Documents remain private unless explicitly published by the owner.
- Only the owner can manage the document vault.
- Non-owner document reads are restricted to published documents.
- Owner-only administrative routes are restricted.
- Session cookies use environment-appropriate security settings.

Never expose environment files, API keys, Telegram credentials, database backups or private uploads in a public repository.

## Technology

| Layer | Technology |
|---|---|
| Backend API | Python, FastAPI |
| Frontend | Next.js, React, TypeScript |
| Database and migrations | SQLAlchemy, Alembic |
| Local database | SQLite |
| AI runtime | Ollama; OpenAI-compatible provider option |
| Document processing | Document parsing and OCR |
| Background work | Persistent job and worker architecture |
| Quality checks | Backend tests, frontend tests, linting, type checking, production build and browser E2E checks |

## Project documentation

- **[Complete User Manual (PDF)](docs/R-Matrix-Complete-User-Manual.pdf)** — step-by-step application guide with screenshots.
- **[Project Brochure (HTML)](docs/R-Matrix-Project-Brochure.html)** — original project brochure covering its principles, stack, architecture, modules and milestones.

The brochure is the original Edition 1.0 project document. This README describes the R Matrix 2.0 implementation.

## Current status and limitations

The R Matrix 2.0 implementation report recorded:

- 564 backend tests passed in the full-suite run, with four logging-dependent tests rerun separately and passing.
- 50 frontend unit tests passed.
- Frontend lint and typecheck completed successfully.
- Production build completed successfully.
- 22 browser end-to-end checks passed.
- An additional focused guest/member browser check passed 8 checks.

These are implementation-report results; rerun the test suites before treating them as the latest project status.

Known limitations recorded for this release:

- PostgreSQL support has not been validated against a live PostgreSQL service or hosted deployment.
- The current worker/scheduler and some rate limiters assume a single backend instance.
- Uploaded documents use the configured local disk path; ephemeral hosting requires persistent storage.
- Memory search is keyword-based rather than semantic.
- Automated backup scheduling and a complete Docker/reverse-proxy setup are not included.
- Production owner login requires Telegram OTP configuration.
- Automation and Remote Access are Coming Soon in the user interface.

## Developer

**Built by xyzcode**

- GitHub: [github.com/xyzcode000](https://github.com/xyzcode000)
- Portfolio: [xyzcode000.xyz](https://xyzcode000.xyz)

R Matrix is an independent project focused on private AI assistance, document intelligence, workspace management and practical automation.

---

<p align="center">
  <strong>R MATRIX — YOUR WORKSPACE. YOUR INTELLIGENCE. YOUR CONTROL.</strong>
</p>
