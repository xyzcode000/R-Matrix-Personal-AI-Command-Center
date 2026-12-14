"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import type { ViewerTarget } from "@/components/documents/answer-view";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { Drawer } from "@/components/ui/drawer";
import { ErrorState, Reference, Skeleton } from "@/components/ui/feedback";
import { Select } from "@/components/ui/field";
import { useToast } from "@/components/ui/toast";
import { errorMessage, errorReference } from "@/lib/api/client";
import {
  deleteDocument,
  getDocument,
  getDocumentChunks,
  getDocumentPages,
  retryDocument,
  suggestDocumentMemories,
} from "@/lib/api/documents";
import { queryKeys } from "@/lib/query/keys";
import { highlightFirstMatch } from "@/lib/text";
import { formatCount, formatBytes } from "@/lib/format";

export function DocumentViewer({
  target,
  onClose,
  onDeleted,
}: {
  target: ViewerTarget | null;
  onClose: () => void;
  onDeleted: (documentId: number) => void;
}) {
  const documentId = target?.documentId ?? 0;
  const [page, setPage] = useState<number | null>(target?.page ?? null);
  const [askingDelete, setAskingDelete] = useState(false);
  const [suggested, setSuggested] = useState<number | null>(null);
  const queryClient = useQueryClient();
  const toast = useToast();

  const documentQuery = useQuery({
    queryKey: queryKeys.documents.detail(documentId),
    queryFn: () => getDocument(documentId),
    enabled: target !== null,
  });

  const pagesQuery = useQuery({
    queryKey: queryKeys.documents.pages(documentId),
    queryFn: () => getDocumentPages(documentId),
    enabled: target !== null,
  });

  const pages = pagesQuery.data ?? [];
  const currentPage = page ?? pages[0]?.page ?? null;

  const chunksQuery = useQuery({
    queryKey: queryKeys.documents.chunks(documentId, currentPage),
    queryFn: () => getDocumentChunks(documentId, { page: currentPage }),
    enabled: target !== null,
  });

  const suggest = useMutation({
    mutationFn: () => suggestDocumentMemories(documentId),
    onSuccess: (items) => setSuggested(items.length),
    onError: (cause) => toast.show(errorMessage(cause), "error"),
  });

  const remove = useMutation({
    mutationFn: () => deleteDocument(documentId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.documents.all() });
      toast.show("Deleted 1 document", "success");
      setAskingDelete(false);
      onDeleted(documentId);
      onClose();
    },
    onError: (cause) => toast.show(errorMessage(cause), "error"),
  });

  const retry = useMutation({
    mutationFn: () => retryDocument(documentId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: queryKeys.documents.all() });
      toast.show("Processing started again", "neutral");
    },
    onError: (cause) => toast.show(errorMessage(cause), "error"),
  });

  const document = documentQuery.data;
  const chunks = chunksQuery.data ?? [];
  const text = chunks
    .map((chunk) => chunk.content)
    .join("\n\n")
    .trim();
  const parts = highlightFirstMatch(text, target?.snippet ?? null);
  const pageIndex = pages.findIndex((entry) => entry.page === currentPage);

  return (
    <Drawer
      open={target !== null}
      onClose={onClose}
      title={document?.display_name ?? target?.documentName ?? "Document"}
      subtitle={
        document ? (
          <span className="tabular">
            {formatBytes(document.file_size)}
            {document.page_count !== null
              ? ` · ${formatCount(document.page_count, "page")}`
              : ""}
          </span>
        ) : null
      }
      wide
      footer={
        document ? (
          <>
            <Button
              variant="secondary"
              onClick={() => suggest.mutate()}
              loading={suggest.isPending}
            >
              Suggest memories
            </Button>
            {document.status === "failed" ? (
              <Button variant="secondary" loading={retry.isPending} onClick={() => retry.mutate()}>
                Retry
              </Button>
            ) : null}
            <Button onClick={() => setAskingDelete(true)}>Delete</Button>
          </>
        ) : null
      }
    >
      <div className="flex flex-col gap-5">
        {documentQuery.isLoading ? (
          <Skeleton lines={4} />
        ) : documentQuery.error ? (
          <ErrorState
            message={errorMessage(documentQuery.error)}
            reference={errorReference(documentQuery.error)}
            onRetry={() => void documentQuery.refetch()}
          />
        ) : (
          <>
            {document?.has_ocr ? (
              <p className="rounded-[var(--radius-control)] border border-line bg-bone/60 px-4 py-2.5 text-sm">
                Text read from a scan may contain mistakes. Check the original.
              </p>
            ) : null}

            {suggested !== null ? (
              <p role="status" className="rounded-[var(--radius-control)] border border-line bg-bone/60 px-4 py-2.5 text-sm">
                {suggested === 0
                  ? "No memories suggested from this document."
                  : `${formatCount(suggested, "memory")} ${
                      suggested === 1 ? "is" : "are"
                    } waiting for review.`}{" "}
                <Link href="/memory" className="text-clay underline underline-offset-4">
                  Open Memory
                </Link>
              </p>
            ) : null}

            <div className="flex flex-wrap items-end gap-3">
              {pages.length > 0 ? (
                <div className="min-w-40">
                  <Select
                    id="viewer-page"
                    aria-label="Page"
                    value={currentPage === null ? "none" : String(currentPage)}
                    onChange={(event) =>
                      setPage(event.target.value === "none" ? null : Number(event.target.value))
                    }
                    options={pages.map((entry) => ({
                      value: entry.page === null ? "none" : String(entry.page),
                      label:
                        entry.page === null
                          ? "No page number"
                          : `Page ${entry.page}`,
                    }))}
                  />
                </div>
              ) : null}

              {pages.length > 1 ? (
                <div className="flex items-center gap-1">
                  <Button
                    variant="secondary"
                    disabled={pageIndex <= 0}
                    onClick={() => {
                      const previous = pages[pageIndex - 1];
                      if (previous) setPage(previous.page);
                    }}
                  >
                    <ChevronLeft aria-hidden className="size-4" />
                    Previous
                  </Button>
                  <Button
                    variant="secondary"
                    disabled={pageIndex === -1 || pageIndex >= pages.length - 1}
                    onClick={() => {
                      const next = pages[pageIndex + 1];
                      if (next) setPage(next.page);
                    }}
                  >
                    Next
                    <ChevronRight aria-hidden className="size-4" />
                  </Button>
                </div>
              ) : null}
            </div>

            {chunksQuery.isLoading ? (
              <Skeleton lines={6} />
            ) : chunksQuery.error ? (
              <ErrorState
                message={errorMessage(chunksQuery.error)}
                reference={errorReference(chunksQuery.error)}
                onRetry={() => void chunksQuery.refetch()}
              />
            ) : text === "" ? (
              <p className="text-sm text-muted">
                This page has no extracted text.{" "}
                {document?.status === "failed"
                  ? "Processing failed, so nothing was read."
                  : ""}
              </p>
            ) : (
              <p className="whitespace-pre-wrap text-sm leading-relaxed">
                {parts.map((part, index) =>
                  part.match ? (
                    <mark
                      key={index}
                      className="rounded-[3px] bg-amber/45 px-0.5 text-walnut"
                    >
                      {part.text}
                    </mark>
                  ) : (
                    <span key={index}>{part.text}</span>
                  ),
                )}
              </p>
            )}

            <p className="text-xs text-muted">
              R Matrix shows the text it read from the file. There is no preview
              of the original document.
            </p>
          </>
        )}
      </div>

      <ConfirmDialog
        open={askingDelete}
        title="Delete 1 document?"
        confirmLabel="Delete"
        onConfirm={() => remove.mutate()}
        onClose={() => setAskingDelete(false)}
        pending={remove.isPending}
      >
        <p className="text-sm">
          This permanently deletes the file, its text and its search data. This
          can&apos;t be undone.
        </p>
        {document ? <Reference value={document.display_name} /> : null}
      </ConfirmDialog>
    </Drawer>
  );
}
