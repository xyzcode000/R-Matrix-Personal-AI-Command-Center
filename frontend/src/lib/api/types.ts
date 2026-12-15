/**
 * Response types for the R Matrix API.
 *
 * The endpoints answer with plain dictionaries, so `backend/openapi.json` has
 * request schemas only and no response schemas (a discrepancy recorded in
 * PROGRESS.md). These types are written from the payload builders in
 * `backend/app/api/v1/*.py` and checked against the real API by the end-to-end
 * tests. Request bodies use the generated types from `schema.ts`.
 */

/** "uploaded" is the moment between the row being written and the job starting. */
export type DocumentStatus = "processing" | "uploaded" | "ready" | "failed";
export type SemanticIndexState = "ready" | "partial" | "pending";

export type DocumentItem = {
  id: number;
  filename: string;
  display_name: string;
  mime_type: string;
  file_size: number;
  checksum: string | null;
  status: DocumentStatus;
  page_count: number | null;
  chunk_count: number;
  error_message: string | null;
  semantic_index: SemanticIndexState;
  has_ocr: boolean | null;
  created_at: string | null;
  deleted_at: string | null;
};

export type DocumentChunk = {
  id: number;
  document_id: number;
  page_number: number | null;
  chunk_index: number;
  content: string;
  char_count: number;
  section_hint: string | null;
  index_status: string;
};

export type Citation = {
  document_id: number | null;
  document_name: string | null;
  page: number | null;
  chunk_id: number | null;
  snippet: string;
  from_ocr: boolean | null;
};

export type AskResult = {
  answer: string;
  grounded: boolean;
  warnings: string[];
  needs_visual_verification: boolean;
  citations: Citation[];
};

export type SearchHit = {
  chunk_id: number;
  document_id: number;
  document_name: string;
  page_number: number | null;
  chunk_index: number;
  content: string;
  section_hint: string | null;
  score: number;
  from_ocr: boolean | null;
  match_type: "both" | "semantic" | "keyword";
};

export type DocumentPage = { page: number | null; chunk_count: number };

export type UploadAccepted = {
  id: number;
  filename: string;
  display_name: string;
  status: DocumentStatus;
  page_count: number | null;
  chunk_count: number;
  file_size: number;
  mime_type: string;
  job_id: number | null;
};

export type BulkDeleteResult = {
  deleted: number[];
  not_found: number[];
  failed?: number[];
};

export type DeleteResult = { deleted: true; permanent: true };

export type Conversation = {
  id: number;
  title: string;
  created_at: string | null;
  model_name: string | null;
  message_count: number;
  last_message_at: string | null;
  archived_at: string | null;
};

export type ChatMessage = {
  id: number;
  role: "user" | "assistant" | "system" | "tool";
  content: string;
  model_name: string | null;
  finish_reason: string | null;
  tool_calls: unknown;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  latency_ms: number | null;
  created_at: string | null;
};

export type ChatReply = {
  conversation_id: number;
  message?: ChatMessage;
  content?: string;
  [key: string]: unknown;
};

export type ConversationCreated = {
  id: number;
  title: string;
  created_at: string | null;
  model_name: string | null;
};

export type BulkConversationDeleteResult = {
  deleted: number[];
  not_found: number[];
  failed: number[];
  memory_items_kept: number;
};

export type MemoryCategory =
  | "profile"
  | "project"
  | "preference"
  | "fact"
  | "temporary";

export type MemoryItem = {
  id: number;
  content: string;
  category: MemoryCategory;
  source_type: string;
  source_id: number | null;
  source_detail: string | null;
  confidence: number | null;
  approval_state: "pending" | "approved" | "rejected";
  approved_at: string | null;
  expires_at: string | null;
  created_at: string | null;
};

export type ProjectStatus = "active" | "paused" | "completed" | "archived";
export type Priority = "low" | "medium" | "high" | "critical";
export type TaskStatus = "pending" | "in_progress" | "completed" | "cancelled";

export type Project = {
  id: number;
  name: string;
  description: string | null;
  status: ProjectStatus;
  priority: Priority;
  start_date_utc: string | null;
  start_date_ist: string | null;
  end_date_utc: string | null;
  end_date_ist: string | null;
  archived_at_utc: string | null;
  archived_at_ist: string | null;
  created_at_utc: string | null;
  created_at_ist: string | null;
};

export type Task = {
  id: number;
  title: string;
  description: string | null;
  project_id: number | null;
  status: TaskStatus;
  priority: Priority;
  due_at_utc: string | null;
  due_at_ist: string | null;
  reminder_at_utc: string | null;
  reminder_at_ist: string | null;
  reminder_sent: boolean;
  completed_at_utc: string | null;
  completed_at_ist: string | null;
  deleted_at_utc: string | null;
  created_at_utc: string | null;
  created_at_ist: string | null;
};

export type TaskEvent = {
  id: number;
  task_id: number;
  event_type: string;
  old_value: Record<string, unknown> | null;
  new_value: Record<string, unknown> | null;
  note: string | null;
  created_at_utc: string | null;
  created_at_ist: string | null;
};

export type Job = {
  id: number;
  job_type: string;
  status: string;
  attempts: number;
  max_attempts: number;
  scheduled_at_utc: string | null;
  scheduled_at_ist: string | null;
  started_at_utc: string | null;
  finished_at_utc: string | null;
  error_message: string | null;
  created_at_utc: string | null;
  created_at_ist: string | null;
};

export type HealthDetailed = {
  status: string;
  version: string;
  environment: string;
  timestamp: string;
  database: "connected" | "unavailable";
  ollama: {
    available: boolean;
    models: string[];
    default_model: string;
    default_model_ready: boolean;
  };
  research: { provider: string; configured: boolean };
  dev_auto_session: boolean;
};

export type StorageStats = {
  database_bytes: number;
  files_bytes: number;
  backups_bytes: number;
  documents: number;
  chunks: number;
  vectors: number;
};

export type CompactResult = {
  bytes_before: number;
  bytes_after: number;
  reclaimed_bytes: number;
};

export type SessionInfo = {
  valid: boolean;
  owner_id?: number;
  expires_at?: string;
  csrf_token?: string;
};

export type DevSessionInfo = {
  authenticated: true;
  expires_at: string;
  csrf_token: string;
  dev_session: true;
};

export type AgentRun = {
  id: number;
  agent_name: string;
  status: string;
  result: Record<string, unknown> | null;
  [key: string]: unknown;
};
