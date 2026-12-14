"use client";

import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useEffect, useEffectEvent } from "react";

import {
  bulkDeleteDocuments,
  compactDatabase,
  getDocument,
  listDocuments,
} from "@/lib/api/documents";
import type { DocumentItem } from "@/lib/api/types";
import {
  PAGE_SIZE,
  UPLOAD_POLL_FAST_MS,
  UPLOAD_POLL_GIVE_UP_MS,
  UPLOAD_POLL_SLOW_AFTER_MS,
  UPLOAD_POLL_SLOW_MS,
} from "@/lib/config";
import { queryKeys } from "@/lib/query/keys";

export function useDocuments(limit: number) {
  return useQuery({
    queryKey: queryKeys.documents.list({ limit, offset: 0 }),
    queryFn: ({ signal }) => listDocuments({ limit, signal }),
    placeholderData: keepPreviousData,
  });
}

/**
 * Poll every document that is still processing: 2 s at first, 5 s after 30 s,
 * and stop after five minutes with an honest "still processing" note.
 */
export function useProcessingWatch(
  documents: DocumentItem[],
  onSettled: (changed: DocumentItem[]) => void,
): void {
  const queryClient = useQueryClient();
  const notify = useEffectEvent(onSettled);

  const processingIds = documents
    .filter((document) => document.status === "processing" || document.status === "uploaded")
    .map((document) => document.id);
  const signature = processingIds.join(",");

  useEffect(() => {
    if (signature === "") return;
    const ids = signature.split(",").map(Number);
    let stopped = false;
    let timer: ReturnType<typeof setTimeout> | null = null;
    const startedAt = Date.now();

    const poll = async () => {
      if (stopped) return;
      const changed: DocumentItem[] = [];
      await Promise.all(
        ids.map(async (id) => {
          try {
            const fresh = await getDocument(id);
            if (fresh.status !== "processing" && fresh.status !== "uploaded") {
              changed.push(fresh);
            }
          } catch {
            // A single failure keeps the row as it is; the next poll retries.
          }
        }),
      );
      if (stopped) return;

      if (changed.length > 0) {
        await queryClient.invalidateQueries({ queryKey: queryKeys.documents.all() });
        notify(changed);
      }

      const elapsed = Date.now() - startedAt;
      if (elapsed >= UPLOAD_POLL_GIVE_UP_MS) return;
      const delay = elapsed >= UPLOAD_POLL_SLOW_AFTER_MS ? UPLOAD_POLL_SLOW_MS : UPLOAD_POLL_FAST_MS;
      timer = setTimeout(poll, delay);
    };

    timer = setTimeout(poll, UPLOAD_POLL_FAST_MS);
    return () => {
      stopped = true;
      if (timer) clearTimeout(timer);
    };
  }, [signature, queryClient]);
}

export function useBulkDeleteDocuments() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (ids: number[]) => bulkDeleteDocuments(ids),
    onMutate: async (ids: number[]) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.documents.all() });
      const snapshot = queryClient.getQueriesData<DocumentItem[]>({
        queryKey: queryKeys.documents.all(),
      });
      const removed = new Set(ids);
      for (const [key, rows] of snapshot) {
        if (!rows) continue;
        queryClient.setQueryData<DocumentItem[]>(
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
      void queryClient.invalidateQueries({ queryKey: queryKeys.documents.all() });
    },
  });
}

export function useCompactDatabase() {
  return useMutation({
    mutationFn: () => compactDatabase(),
  });
}

export { PAGE_SIZE };
