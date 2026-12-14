"use client";

import { useQueryClient } from "@tanstack/react-query";
import { Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import type { ViewerTarget } from "@/components/documents/answer-view";
import { AskPanel } from "@/components/documents/ask-panel";
import { DocumentList } from "@/components/documents/document-list";
import { DocumentViewer } from "@/components/documents/document-viewer";
import { UploadProgress } from "@/components/documents/upload-progress";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { errorMessage } from "@/lib/api/client";
import { retryDocument } from "@/lib/api/documents";
import type { DocumentItem } from "@/lib/api/types";
import { ALLOWED_UPLOAD_EXTENSIONS, PAGE_SIZE } from "@/lib/config";
import { useDocuments, useProcessingWatch } from "@/lib/documents/hooks";
import { useUploadQueue } from "@/lib/documents/use-upload-queue";
import { queryKeys } from "@/lib/query/keys";

const ACCEPT = ALLOWED_UPLOAD_EXTENSIONS.join(",");

export function DocumentsScreen() {
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [viewer, setViewer] = useState<ViewerTarget | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const toast = useToast();
  const queryClient = useQueryClient();
  const queue = useUploadQueue();

  const documentsQuery = useDocuments(limit);
  const documents = documentsQuery.data ?? [];

  useProcessingWatch(documents, (changed) => {
    for (const document of changed) {
      toast.show(
        document.status === "ready"
          ? `${document.display_name} is ready`
          : document.status === "failed"
            ? `${document.display_name} could not be read`
            : `${document.display_name} is now ${document.status}`,
        document.status === "failed" ? "error" : "success",
      );
    }
  });

  const addFiles = queue.add;

  // Dropping a file anywhere on the page adds it; the overlay says so.
  useEffect(() => {
    let depth = 0;
    const hasFiles = (event: DragEvent) =>
      Array.from(event.dataTransfer?.types ?? []).includes("Files");

    const onDragEnter = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      depth += 1;
      setDragging(true);
    };
    const onDragOver = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
    };
    const onDragLeave = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      depth -= 1;
      if (depth <= 0) setDragging(false);
    };
    const onDrop = (event: DragEvent) => {
      if (!hasFiles(event)) return;
      event.preventDefault();
      depth = 0;
      setDragging(false);
      const files = Array.from(event.dataTransfer?.files ?? []);
      if (files.length > 0) addFiles(files);
    };

    window.addEventListener("dragenter", onDragEnter);
    window.addEventListener("dragover", onDragOver);
    window.addEventListener("dragleave", onDragLeave);
    window.addEventListener("drop", onDrop);
    return () => {
      window.removeEventListener("dragenter", onDragEnter);
      window.removeEventListener("dragover", onDragOver);
      window.removeEventListener("dragleave", onDragLeave);
      window.removeEventListener("drop", onDrop);
    };
  }, [addFiles]);


  const retry = async (document: DocumentItem) => {
    try {
      await retryDocument(document.id);
      await queryClient.invalidateQueries({ queryKey: queryKeys.documents.all() });
      toast.show("Processing started again", "neutral");
    } catch (error) {
      toast.show(errorMessage(error), "error");
    }
  };

  return (
    <div className="flex flex-col gap-10 pb-16">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 tabIndex={-1} className="text-[2.25rem] leading-tight outline-none">
          Documents
        </h1>
        <Button onClick={() => fileInput.current?.click()}>
          <Upload aria-hidden className="size-4" />
          Upload
        </Button>
      </div>

      <input
        ref={fileInput}
        type="file"
        multiple
        accept={ACCEPT}
        className="hidden"
        onChange={(event) => {
          const files = Array.from(event.target.files ?? []);
          // Reset so picking the same file twice still fires a change event.
          event.target.value = "";
          if (files.length > 0) addFiles(files);
        }}
      />

      <UploadProgress queue={queue} />

      <AskPanel documents={documents} onOpenViewer={setViewer} />

      <DocumentList
        documents={documents}
        limit={limit}
        isLoading={documentsQuery.isLoading}
        isFetching={documentsQuery.isFetching}
        error={documentsQuery.error}
        onRetryLoad={() => void documentsQuery.refetch()}
        onShowMore={() => setLimit((current) => current + PAGE_SIZE)}
        onOpen={(document) =>
          setViewer({
            documentId: document.id,
            documentName: document.display_name,
            page: null,
            snippet: null,
          })
        }
        onRetryDocument={(document) => void retry(document)}
        onUpload={() => fileInput.current?.click()}
      />

      <DocumentViewer
        // A new key per target, so the page state starts from the citation.
        key={viewer ? `${viewer.documentId}-${viewer.page ?? "start"}` : "closed"}
        target={viewer}
        onClose={() => setViewer(null)}
        onDeleted={() => setViewer(null)}
      />

      {dragging ? (
        <div
          aria-hidden
          className="pointer-events-none fixed inset-0 z-40 flex items-center justify-center border-4 border-clay bg-linen/85"
        >
          <p className="font-display text-3xl">Drop your files here</p>
        </div>
      ) : null}

      <div aria-live="polite" className="sr-only">
        {queue.isBusy ? "Uploading" : ""}
      </div>
    </div>
  );
}
