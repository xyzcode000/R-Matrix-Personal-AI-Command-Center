"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useRef, useState } from "react";

import type { UploadAccepted } from "@/lib/api/types";
import { queryKeys } from "@/lib/query/keys";
import { partitionUploadFiles, uploadDocumentFile, type UploadRejection } from "@/lib/upload";

export type UploadRow = {
  key: number;
  name: string;
  size: number;
  percent: number;
  state: "waiting" | "sending" | "accepted" | "error";
  message?: string;
};

export type UploadQueue = {
  rows: UploadRow[];
  rejected: UploadRejection[];
  isBusy: boolean;
  add: (files: File[]) => void;
  dismissRejection: (index: number) => void;
  clearFinished: () => void;
};

/**
 * Files go one at a time, so progress stays honest and a phone never has many
 * large files in flight at once. Each accepted file starts the processing poll.
 */
export function useUploadQueue(): UploadQueue {
  const queryClient = useQueryClient();
  const [rows, setRows] = useState<UploadRow[]>([]);
  const [rejected, setRejected] = useState<UploadRejection[]>([]);
  const nextKey = useRef(1);
  const busy = useRef(false);
  const queued = useRef<Array<{ key: number; file: File }>>([]);

  const update = useCallback((key: number, patch: Partial<UploadRow>) => {
    setRows((current) =>
      current.map((row) => (row.key === key ? { ...row, ...patch } : row)),
    );
  }, []);

  const runQueue = useCallback(async () => {
    if (busy.current) return;
    busy.current = true;
    try {
      for (;;) {
        const next = queued.current.shift();
        if (!next) break;
        update(next.key, { state: "sending", percent: 0 });
        try {
          const accepted: UploadAccepted = await uploadDocumentFile(next.file, {
            onProgress: (percent) => update(next.key, { percent }),
          }).promise;
          update(next.key, { state: "accepted", percent: 100 });
          await queryClient.invalidateQueries({ queryKey: queryKeys.documents.all() });
          // The row now exists in the list with its real status.
          setTimeout(() => {
            setRows((current) => current.filter((row) => row.key !== next.key));
          }, 2500);
          void accepted;
        } catch (error) {
          update(next.key, {
            state: "error",
            message: error instanceof Error ? error.message : "The upload failed.",
          });
        }
      }
    } finally {
      busy.current = false;
      setRows((current) => current.map((row) => row));
    }
  }, [queryClient, update]);

  const add = useCallback(
    (files: File[]) => {
      if (files.length === 0) return;
      const { accepted, rejected: refused } = partitionUploadFiles(files);
      setRejected((current) => [...current, ...refused].slice(-6));
      if (accepted.length === 0) return;
      const added = accepted.map((file) => ({
        key: nextKey.current++,
        file,
      }));
      queued.current.push(...added);
      setRows((current) => [
        ...current,
        ...added.map(({ key, file }) => ({
          key,
          name: file.name,
          size: file.size,
          percent: 0,
          state: "waiting" as const,
        })),
      ]);
      void runQueue();
    },
    [runQueue],
  );

  const dismissRejection = useCallback((index: number) => {
    setRejected((current) => current.filter((_, position) => position !== index));
  }, []);

  const clearFinished = useCallback(() => {
    setRows((current) =>
      current.filter((row) => row.state === "sending" || row.state === "error"),
    );
  }, []);

  return {
    rows,
    rejected,
    isBusy: rows.some((row) => row.state === "sending" || row.state === "waiting"),
    add,
    dismissRejection,
    clearFinished,
  };
}
