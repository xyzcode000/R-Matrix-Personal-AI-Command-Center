R Matrix 2.0 — Personal AI Command Center
One intelligence. Your entire digital workspace.
R Matrix is a personal AI command center that brings document intelligence, AI conversations, curated memory, project and task management, and workspace controls into one focused interface.
Built by xyzcode.
<p align="center">
  <a href="docs/R-Matrix-Complete-User-Manual.pdf"><strong>📘 Complete User Manual (PDF)</strong></a>
  &nbsp; · &nbsp;
  <a href="docs/R-Matrix-Project-Brochure.html"><strong>📄 Project Brochure (HTML)</strong></a>
</p>
> The PDF manual is being prepared with real application screenshots. The brochure is the original project brochure (Edition 1.0, December 2026).
---
Contents
Overview
Features
Accounts and workspaces
Getting started
How to use R Matrix
Privacy and document permissions
Technology
Project documentation
Current status and limitations
Developer
---
Overview
R Matrix combines the everyday parts of a digital workspace with an AI assistant:
Work with documents and ask questions grounded in their contents.
Keep conversations in a persistent AI chat.
Maintain a separate, curated memory for each workspace.
Organise projects and tasks.
Review workspace activity and system information from the Command Center.
Use guest access or create a registered account, while the owner retains administrative controls.
The application is designed around clear permissions, isolated workspaces, and honest system status. Features that are not ready for normal use are labelled Coming Soon rather than presented as active tools.
Features
Area	What it does	Availability
Documents	Browse available documents and work with published material. Owner accounts can upload, replace, rename, publish, unpublish, and delete documents.	Available; management is owner-only
AI Chat	Chat with the configured AI provider. Conversations are stored in the current workspace. Document retrieval is used when the question calls for it.	Available when an AI provider is configured
Memory	View and manage workspace-specific memory. Memory is kept separate between workspaces.	Available
Work	Organise projects and tasks in a workspace.	Available
Command Center	Review the workspace's command-center view and available system information.	Available; some controls depend on account permissions
Automation	A future home for automation workflows.	Coming Soon
Remote Access	A future home for remote-access features.	Coming Soon
Documents
Documents are private by default. The owner controls the document vault:
Upload and replace files.
Update document display names and metadata.
Publish or unpublish documents.
Delete documents or perform bulk deletion.
Retry or reprocess documents where supported.
Other accounts can read only documents that the owner has explicitly published. Private documents are not available to other workspaces.
AI Chat
AI Chat provides persistent conversations inside the active workspace. It uses the configured AI provider and can use document context for document-related questions. General conversational turns avoid unnecessary document retrieval.
Memory
Memory is workspace-isolated. A guest or registered member has their own memory space; it is not shared with the owner's private memory.
Work
Use Work to organise projects and tasks within the active workspace. Records are scoped to the signed-in workspace.
Coming Soon
Automation and Remote Access are intentionally presented as Coming Soon in the current interface. Their backend integrations are retained, but the user-facing workflow is not currently offered as an active feature.
---
Accounts and workspaces
R Matrix 2.0 supports three account types:
Guest — enter the workspace without creating login credentials. Guest data is isolated to that guest workspace.
Registered member — create an account with a username and password. Registering from a guest session converts that guest workspace, preserving its conversations.
Owner — the original owner account. Owner sign-in retains the existing password and Telegram one-time-password flow when configured.
The application identifies the active workspace from the authenticated session. A user cannot select another workspace by supplying an owner ID in the interface.
Getting started
Open the R Matrix website.
Choose Enter R Matrix to open the application.
Continue as a guest, sign in, or create an account using the available sign-in screen.
Use the left navigation to open Documents, AI Chat, Memory, Work, or Command Center.
Sign out when finished, especially on a shared device.
---
Getting started
Requirements
Windows, macOS, or Linux development environment.
Python 3.11 or newer.
Node.js and npm compatible with the frontend project.
Git.
An AI provider for AI Chat. Local development can use Ollama.
Local development
The repository contains separate `backend/` and `frontend/` applications. Configure the backend environment using the supplied example file and keep real credentials in your local `.env` file. Never commit `.env`, database files, uploaded documents, or provider secrets.
Backend
```powershell
cd backend
.\.venv\Scripts\Activate.ps1
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```
Frontend — in a second terminal:
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000` in your browser.
If the virtual environment or dependencies have not been installed yet, follow the repository's backend dependency and environment setup files before starting Uvicorn. Configure the frontend's backend URL and allowed backend origins for your local setup.
Local AI with Ollama
Install and start Ollama.
Pull the model configured in the backend environment (the development setup has used `llama3`).
Confirm the configured Ollama base URL and model name in the backend environment.
Open AI Chat and send a test message.
The application can also be configured for an OpenAI-compatible provider. Provider credentials must be stored in environment variables and must never be committed.
---
How to use R Matrix
1. Documents
Open Documents from the application sidebar.
Guest and member workspaces can browse documents that the owner has published.
The owner can use the vault controls to upload a file, edit its display name, replace it, publish or unpublish it, or delete it.
Open an available document to inspect its contents.
Use document search or document questions where available to locate relevant information.
Important: Uploading, replacing, publishing, unpublishing, and deleting are owner-only actions. New documents start as private.
2. AI Chat
Open AI Chat.
Start or select a conversation.
Enter a question and send it.
For questions about documents, name the relevant document or ask a clear question about its contents.
Continue the conversation; history belongs to the active workspace.
3. Memory
Open Memory.
Review the memory items available in the current workspace.
Use the available controls to manage the items shown.
Remember that guest/member memory is separate from the owner's memory.
4. Work
Open Work.
Use the project and task areas to organise work.
Create or update records using the controls shown in the interface.
Keep due dates and task status current so the workspace remains useful.
5. Command Center
Open Command Center.
Review the information and controls available to your account type.
Owner-only administrative information and actions remain restricted to the owner.
6. Automation and Remote Access
These pages are marked Coming Soon in the current user interface. They are not active user workflows in this release.
---
Privacy and document permissions
R Matrix 2.0 uses workspace isolation and role-aware access:
Guest, member, and owner data are scoped to their own workspace.
Documents are private unless the owner explicitly publishes them.
Only the owner can manage the document vault.
Non-owner document reads are restricted to the published-document set.
Owner-only administrative routes are not available to guest/member accounts.
Session cookies are configured with security flags appropriate to the environment.
Do not expose environment files, API keys, Telegram credentials, database backups, or private uploads in a public repository.
---
Technology
Layer	Technology
Backend API	Python, FastAPI
Frontend	Next.js, React, TypeScript
Database and migrations	SQLAlchemy, Alembic; SQLite for local use, PostgreSQL URL support
AI runtime	Ollama by default; OpenAI-compatible provider option
Document processing	Local document parsing and OCR pipeline
Background work	Persistent job and worker architecture
Quality checks	Backend tests, frontend tests, linting, type checking, production build, browser E2E checks
---
Project documentation
Complete User Manual (PDF) — step-by-step application guide with screenshots.
Project Brochure (HTML) — original Edition 1.0 brochure covering the project's principles, stack, architecture, modules, milestones, and deployment direction.
AI Performance Notes — measured retrieval and response-stage observations.
Deployment Guide — deployment preparation and configuration checklist.
The brochure is the original December 2026 project document. It describes an earlier project snapshot; this README describes the R Matrix 2.0 implementation status.
---
Current status and limitations
The R Matrix 2.0 implementation report records:
564 backend tests passed in the full-suite run, with four logging-dependent tests rerun separately and passing.
50 frontend unit tests passed.
Frontend lint and typecheck completed successfully.
Production build completed successfully.
22 browser end-to-end checks passed.
An additional focused guest/member browser check passed 8 checks.
Known limitations recorded for this release:
PostgreSQL support has not yet been validated against a live PostgreSQL service or a real hosted deployment.
The current worker/scheduler and some rate limiters assume a single backend instance.
Uploaded documents are stored on the configured local disk path; ephemeral hosting storage is not suitable without persistent storage.
Memory search is keyword-based rather than semantic.
Automated backup scheduling and a complete Docker/reverse-proxy setup are not included.
Production owner login requires Telegram OTP configuration.
Automation and Remote Access are Coming Soon in the user interface.
Deployment is not part of this documentation release. The project has not been deployed or pushed as part of preparing these documents.
---
Developer
Built by xyzcode
Portfolio: xyzcode000.xyz
GitHub: github.com/xyzcode000
---
<p align="center">
  <strong>R MATRIX</strong><br/>
  Personal AI Command Center<br/>
  <em>One Intelligence. Your Entire Digital World.</em>
</p>
