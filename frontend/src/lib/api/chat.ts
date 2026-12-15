import {
  ApiError,
  apiFetch,
  currentCsrfToken,
  errorFromResponse,
  reestablishSessionOnce,
} from "@/lib/api/client";
import type {
  BulkConversationDeleteResult,
  ChatMessage,
  Conversation,
  ConversationCreated,
} from "@/lib/api/types";
import { API_BASE } from "@/lib/config";
import { readSseStream, type SseEvent } from "@/lib/sse";

export function listConversations(options: {
  limit: number;
  offset?: number;
  signal?: AbortSignal;
}): Promise<Conversation[]> {
  const params = new URLSearchParams({ limit: String(options.limit) });
  if (options.offset) params.set("offset", String(options.offset));
  return apiFetch<Conversation[]>(`/api/v1/conversations?${params.toString()}`, {
    signal: options.signal,
  });
}

export function createConversation(payload: {
  title?: string;
  model?: string;
} = {}): Promise<ConversationCreated> {
  return apiFetch<ConversationCreated>("/api/v1/conversations", {
    method: "POST",
    body: payload,
  });
}

export function listMessages(
  conversationId: number,
  options: { limit?: number; offset?: number; signal?: AbortSignal } = {},
): Promise<ChatMessage[]> {
  const params = new URLSearchParams({ limit: String(options.limit ?? 500) });
  if (options.offset) params.set("offset", String(options.offset));
  return apiFetch<ChatMessage[]>(
    `/api/v1/conversations/${conversationId}/messages?${params.toString()}`,
    { signal: options.signal },
  );
}

export function bulkDeleteConversations(
  ids: number[],
): Promise<BulkConversationDeleteResult> {
  return apiFetch<BulkConversationDeleteResult>("/api/v1/conversations/bulk-delete", {
    method: "POST",
    body: { ids },
  });
}

async function openChatStream(
  conversationId: number,
  message: string,
  signal: AbortSignal | undefined,
  csrfToken: string | null,
): Promise<Response> {
  const headers = new Headers({
    Accept: "text/event-stream",
    "Content-Type": "application/json",
  });
  if (csrfToken) headers.set("X-CSRF-Token", csrfToken);
  try {
    return await fetch(`${API_BASE}/api/v1/conversations/${conversationId}/chat`, {
      method: "POST",
      headers,
      body: JSON.stringify({ message, stream: true }),
      credentials: "include",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(
      0,
      "network_error",
      `Can't reach the R Matrix server at ${API_BASE.replace(/^https?:\/\//, "")}.`,
    );
  }
}

/**
 * Stream one chat turn over Server-Sent Events.
 *
 * The client timeout is not applied here: a cold local model can take a long
 * time to start, and the server has its own model limit. The request stops only
 * when the caller aborts its controller or the server ends the stream.
 */
export async function* streamChatMessage(
  conversationId: number,
  message: string,
  signal?: AbortSignal,
): AsyncGenerator<SseEvent> {
  let response = await openChatStream(
    conversationId,
    message,
    signal,
    currentCsrfToken(),
  );

  if (!response.ok) {
    let error = await errorFromResponse(response);
    if (error.status === 401 || error.code === "csrf_failed") {
      const token = await reestablishSessionOnce();
      if (token) {
        response = await openChatStream(conversationId, message, signal, token);
        if (!response.ok) error = await errorFromResponse(response);
      }
    }
    if (!response.ok) throw error;
  }

  if (!response.body) {
    throw new ApiError(0, "empty_stream", "The server sent no reply stream.");
  }
  yield* readSseStream(response.body);
}
