import { apiFetch } from "@/lib/api/client";
import type {
  AskResult,
  BulkDeleteResult,
  CompactResult,
  DocumentChunk,
  DocumentItem,
  DocumentPage,
  MemoryItem,
  SearchHit,
} from "@/lib/api/types";

export function listDocuments(options: {
  limit: number;
  offset?: number;
  status?: string;
  signal?: AbortSignal;
}): Promise<DocumentItem[]> {
  const params = new URLSearchParams({ limit: String(options.limit) });
  if (options.offset) params.set("offset", String(options.offset));
  if (options.status) params.set("status", options.status);
  return apiFetch<DocumentItem[]>(`/api/v1/documents?${params.toString()}`, {
    signal: options.signal,
  });
}

export function getDocument(id: number, signal?: AbortSignal): Promise<DocumentItem> {
  return apiFetch<DocumentItem>(`/api/v1/documents/${id}`, { signal });
}

export function getDocumentChunks(
  id: number,
  options: { page?: number | null; limit?: number; offset?: number } = {},
): Promise<DocumentChunk[]> {
  const params = new URLSearchParams({ limit: String(options.limit ?? 200) });
  if (options.page) params.set("page", String(options.page));
  if (options.offset) params.set("offset", String(options.offset));
  return apiFetch<DocumentChunk[]>(
    `/api/v1/documents/${id}/chunks?${params.toString()}`,
  );
}

export function getDocumentPages(id: number): Promise<DocumentPage[]> {
  return apiFetch<DocumentPage[]>(`/api/v1/documents/${id}/pages`);
}

export function retryDocument(id: number): Promise<DocumentItem> {
  return apiFetch<DocumentItem>(`/api/v1/documents/${id}/retry`, { method: "POST" });
}

export function deleteDocument(id: number): Promise<{ deleted: true }> {
  return apiFetch<{ deleted: true }>(`/api/v1/documents/${id}`, { method: "DELETE" });
}

export function bulkDeleteDocuments(ids: number[]): Promise<BulkDeleteResult> {
  return apiFetch<BulkDeleteResult>("/api/v1/documents/bulk-delete", {
    method: "POST",
    body: { ids },
  });
}

export function searchDocumentChunks(payload: {
  query: string;
  document_id?: number | null;
  limit?: number;
}): Promise<SearchHit[]> {
  return apiFetch<SearchHit[]>("/api/v1/documents/search", {
    method: "POST",
    body: {
      query: payload.query,
      document_id: payload.document_id ?? null,
      limit: payload.limit ?? 10,
    },
  });
}

export function askDocuments(
  payload: {
    question: string;
    document_ids?: number[] | null;
    limit?: number;
  },
  signal?: AbortSignal,
): Promise<AskResult> {
  return apiFetch<AskResult>(
    "/api/v1/documents/ask",
    {
      method: "POST",
      body: {
        question: payload.question,
        document_ids: payload.document_ids?.length ? payload.document_ids : null,
        limit: payload.limit ?? 6,
      },
      signal,
    },
  );
}

export function suggestDocumentMemories(id: number): Promise<MemoryItem[]> {
  return apiFetch<MemoryItem[]>(`/api/v1/documents/${id}/suggest-memory`, {
    method: "POST",
  });
}

export function compactDatabase(): Promise<CompactResult> {
  return apiFetch<CompactResult>("/api/v1/system/compact", { method: "POST" });
}
