"use client";

import {
  AlertTriangle,
  FileSpreadsheet,
  FileText,
  Image as ImageIcon,
  Loader2,
  Presentation,
  RotateCw,
} from "lucide-react";
import { useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { TextInput } from "@/components/ui/field";
import { Chip, SelectionBar } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { errorMessage, errorReference } from "@/lib/api/client";
import type { DocumentItem } from "@/lib/api/types";
import { cn } from "@/lib/cn";
import { DEBOUNCE_MS } from "@/lib/config";
import {
  useBulkDeleteDocuments,
  useCompactDatabase,
} from "@/lib/documents/hooks";
import { formatBytes, formatCount } from "@/lib/format";
import { formatIstDate } from "@/lib/time";
import { useDebouncedValue } from "@/lib/use-debounced";

function iconFor(document: DocumentItem) {
  const mime = document.mime_type.toLowerCase();
  const name = document.display_name.toLowerCase();
  if (mime.startsWith("image/")) return ImageIcon;
  if (name.endsWith(".xlsx") || name.endsWith(".csv")) return FileSpreadsheet;
  if (name.endsWith(".pptx")) return Presentation;
  return FileText;
}

function StatusChip({ document }: { document: DocumentItem }) {
  if (document.status === "processing" || document.status === "uploaded") {
    return (
      <Chip tone="attention">
        <span className="inline-flex items-center gap-1">
          <Loader2 aria-hidden className="size-3 animate-spin" />
          Processing
        </span>
      </Chip>
    );
  }
  if (document.status === "failed") {
    return <Chip tone="problem">Failed</Chip>;
  }
  return <Chip tone="ready">Ready</Chip>;
}

export function DocumentList({
  documents,
  limit,
  isLoading,
  isFetching,
  error,
  onRetryLoad,
  onShowMore,
  onOpen,
  onRetryDocument,
  onUpload,
}: {
  documents: DocumentItem[];
  limit: number;
  isLoading: boolean;
  isFetching: boolean;
  error: unknown;
  onRetryLoad: () => void;
  onShowMore: () => void;
  onOpen: (document: DocumentItem) => void;
  onRetryDocument: (document: DocumentItem) => void;
  onUpload: () => void;
}) {
  const [filter, setFilter] = useState("");
  const debouncedFilter = useDebouncedValue(filter, DEBOUNCE_MS);
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [compacted, setCompacted] = useState<number | null>(null);
  const anchorIndex = useRef<number | null>(null);
  const toast = useToast();
  const remove = useBulkDeleteDocuments();
  const compact = useCompactDatabase();

  const visible = useMemo(() => {
    const needle = debouncedFilter.trim().toLowerCase();
    if (needle === "") return documents;
    return documents.filter(
      (document) =>
        document.display_name.toLowerCase().includes(needle) ||
        document.filename.toLowerCase().includes(needle),
    );
  }, [documents, debouncedFilter]);

  const selectedDocuments = documents.filter((document) => selected.includes(document.id));

  const toggleRow = (index: number, id: number, extendRange: boolean) => {
    if (extendRange && anchorIndex.current !== null) {
      const start = Math.min(anchorIndex.current, index);
      const end = Math.max(anchorIndex.current, index);
      const range = visible.slice(start, end + 1).map((document) => document.id);
      setSelected((current) => Array.from(new Set([...current, ...range])));
      return;
    }
    anchorIndex.current = index;
    setSelected((current) =>
      current.includes(id) ? current.filter((value) => value !== id) : [...current, id],
    );
  };

  const stopSelecting = () => {
    setSelecting(false);
    setSelected([]);
    anchorIndex.current = null;
  };

  const confirmDelete = () => {
    const ids = [...selected];
    const count = ids.length;
    remove.mutate(ids, {
      onSuccess: (result) => {
        const deletedCount = result?.deleted?.length ?? count;
        toast.show(
          deletedCount === 1 ? "Deleted 1 document" : `Deleted ${deletedCount} documents`,
          "success",
        );
        setCompacted(null);
        stopSelecting();
        setConfirmOpen(false);
      },
      onError: (cause) => {
        toast.show(errorMessage(cause), "error");
        setConfirmOpen(false);
      },
    });
  };

  const names = selectedDocuments.slice(0, 3).map((document) => document.display_name);
  const extra = selectedDocuments.length - names.length;

  return (
    <section aria-labelledby="list-title" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex flex-col gap-1">
          <h2 id="list-title" className="font-display text-2xl leading-tight">
            Your documents
          </h2>
          <p className="text-sm text-muted">
            {documents.length === 0
              ? "Nothing here yet."
              : `${formatCount(documents.length, "document")} loaded${
                  debouncedFilter.trim() === ""
                    ? ""
                    : `, ${visible.length} matching`
                }.`}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="w-52">
            <label htmlFor="document-filter" className="sr-only">
              Filter by name
            </label>
            <TextInput
              id="document-filter"
              type="search"
              value={filter}
              placeholder="Filter by name"
              onChange={(event) => setFilter(event.target.value)}
            />
          </div>
          {documents.length > 0 ? (
            <Button variant="secondary" onClick={selecting ? stopSelecting : () => setSelecting(true)}>
              {selecting ? "Done" : "Select"}
            </Button>
          ) : null}
        </div>
      </div>

      {selecting ? (
        <div className="flex items-center justify-between gap-3 rounded-[var(--radius-control)] border border-line bg-bone/40 px-4 py-2">
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              className="size-4 accent-[var(--color-clay)]"
              checked={visible.length > 0 && visible.every((document) => selected.includes(document.id))}
              onChange={(event) => {
                setSelected(event.target.checked ? visible.map((document) => document.id) : []);
                anchorIndex.current = null;
              }}
            />
            Select all loaded
          </label>
          <p className="text-xs text-muted">Shift-click a box to take a range.</p>
        </div>
      ) : null}

      {isLoading ? (
        <div className="flex flex-col gap-3">
          <Skeleton lines={1} className="w-2/3" />
          <Skeleton lines={4} />
        </div>
      ) : error && documents.length === 0 ? (
        <ErrorState
          message={errorMessage(error)}
          reference={errorReference(error)}
          onRetry={onRetryLoad}
          offline={error instanceof Error && error.message.includes("Can't reach")}
        />
      ) : documents.length === 0 ? (
        <EmptyState
          title="Add your first document"
          description="Drop in a PDF, a photo of a card, a Word file or a spreadsheet. Everything stays on this computer."
          action={<Button onClick={onUpload}>Upload a file</Button>}
        />
      ) : visible.length === 0 ? (
        <p className="text-sm text-muted">
          No loaded document matches “{debouncedFilter.trim()}”.
        </p>
      ) : (
        <ul aria-busy={isFetching} className="flex flex-col">
          {visible.map((document, index) => {
            const Icon = iconFor(document);
            const isSelected = selected.includes(document.id);
            return (
              <li
                key={document.id}
                className={cn(
                  "flex items-start gap-3 border-b border-line py-3",
                  isSelected && "bg-bone/40",
                )}
              >
                {selecting ? (
                  <input
                    type="checkbox"
                    aria-label={`Select ${document.display_name}`}
                    className="mt-1 size-4 shrink-0 accent-[var(--color-clay)]"
                    checked={isSelected}
                    onClick={(event) => toggleRow(index, document.id, event.shiftKey)}
                    onChange={() => undefined}
                  />
                ) : null}

                <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-muted" />

                <div className="flex min-w-0 flex-1 flex-col gap-1">
                  <button
                    type="button"
                    onClick={() => onOpen(document)}
                    className="w-fit truncate text-left text-sm font-semibold underline decoration-transparent underline-offset-4 transition-colors duration-[var(--motion-150)] hover:decoration-line"
                  >
                    {document.display_name}
                  </button>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <StatusChip document={document} />
                    {document.has_ocr !== false ? (
                      <Chip tone="neutral">Scanned</Chip>
                    ) : null}
                    {document.semantic_index !== "ready" ? (
                      <Chip tone="neutral">Basic search only</Chip>
                    ) : null}
                  </div>
                  <p className="text-xs text-muted tabular">
                    {document.page_count !== null
                      ? `${formatCount(document.page_count, "page")} · `
                      : ""}
                    {formatBytes(document.file_size)} · {formatIstDate(document.created_at)}
                  </p>
                  {document.status === "failed" ? (
                    <div className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="flex items-start gap-1.5 text-clay">
                        <AlertTriangle aria-hidden className="mt-0.5 size-3.5 shrink-0" />
                        {document.error_message ?? "Processing failed."}
                      </span>
                      <Button variant="quiet" onClick={() => onRetryDocument(document)}>
                        <RotateCw aria-hidden className="size-3.5" />
                        Retry
                      </Button>
                    </div>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {documents.length >= limit ? (
        <div>
          <Button variant="secondary" onClick={onShowMore} loading={isFetching && !isLoading}>
            Show more
          </Button>
        </div>
      ) : null}

      {compacted !== null ? (
        <p className="text-sm text-muted">
          {compacted === 0
            ? "The database was already compact. Nothing was reclaimed."
            : `Compacted. ${formatBytes(compacted)} reclaimed.`}
        </p>
      ) : null}

      <SpaceHint
        onCompact={() => {
          compact.mutate(undefined, {
            onSuccess: (result) => setCompacted(result?.reclaimed_bytes ?? 0),
            onError: (cause) => toast.show(errorMessage(cause), "error"),
          });
        }}
        pending={compact.isPending}
      />

      {selecting && selected.length > 0 ? (
        <SelectionBar count={selected.length}>
          <Button variant="secondary" onClick={stopSelecting}>
            Cancel
          </Button>
          <Button onClick={() => setConfirmOpen(true)}>
            Delete {selected.length === 1 ? "1 document" : `${selected.length} documents`}
          </Button>
        </SelectionBar>
      ) : null}

      <ConfirmDialog
        open={confirmOpen}
        title={
          selected.length === 1 ? "Delete 1 document?" : `Delete ${selected.length} documents?`
        }
        description={
          names.length > 0
            ? `${names.join(", ")}${extra > 0 ? ` and ${extra} more` : ""}.`
            : undefined
        }
        confirmLabel={selected.length === 1 ? "Delete" : `Delete ${selected.length}`}
        onConfirm={confirmDelete}
        onClose={() => setConfirmOpen(false)}
        pending={remove.isPending}
      >
        <p className="text-sm text-walnut">
          This permanently deletes the files, their text and their search data. This
          can&apos;t be undone.
        </p>
      </ConfirmDialog>
    </section>
  );
}

function SpaceHint({
  onCompact,
  pending,
}: {
  onCompact: () => void;
  pending: boolean;
}) {
  return (
    <p className="flex flex-wrap items-center gap-2 text-xs text-muted">
      Space is freed once you compact the database.
      <Button variant="quiet" onClick={onCompact} loading={pending}>
        Compact now
      </Button>
    </p>
  );
}
