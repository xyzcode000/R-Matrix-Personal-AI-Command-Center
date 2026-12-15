"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import {
  bulkDeleteConversations,
  createConversation,
  listConversations,
  listMessages,
} from "@/lib/api/chat";
import type { Conversation } from "@/lib/api/types";
import { queryKeys } from "@/lib/query/keys";

export function useConversations(limit: number) {
  return useQuery({
    queryKey: queryKeys.conversations.list(limit, 0),
    queryFn: ({ signal }) => listConversations({ limit, offset: 0, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useMessages(conversationId: number | null) {
  return useQuery({
    queryKey: queryKeys.conversations.messages(conversationId ?? 0),
    queryFn: ({ signal }) => listMessages(conversationId ?? 0, { limit: 500, signal }),
    enabled: conversationId !== null,
  });
}

export function useCreateConversation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: () => createConversation(),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.conversations.all() });
    },
  });
}

/** Removes the chats at once, puts them back if the call fails, then refreshes. */
export function useBulkDeleteConversations() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (ids: number[]) => bulkDeleteConversations(ids),
    onMutate: async (ids: number[]) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.conversations.all() });
      const snapshot = queryClient.getQueriesData<Conversation[]>({
        queryKey: ["conversations", "list"],
      });
      const removed = new Set(ids);
      for (const [key, rows] of snapshot) {
        if (!rows) continue;
        queryClient.setQueryData<Conversation[]>(
          key,
          rows.filter((row) => !removed.has(row.id)),
        );
      }
      return { snapshot };
    },
    onError: (_error, _ids, context) => {
      for (const [key, rows] of context?.snapshot ?? []) {
        queryClient.setQueryData(key, rows);
      }
    },
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: queryKeys.conversations.all() });
    },
  });
}
