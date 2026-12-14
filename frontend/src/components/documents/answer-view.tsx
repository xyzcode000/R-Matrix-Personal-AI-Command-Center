"use client";

import { AlertTriangle, Check, ScanLine } from "lucide-react";

import type { AskResult, Citation } from "@/lib/api/types";
import { cn } from "@/lib/cn";

export type ViewerTarget = {
  documentId: number;
  documentName: string;
  page: number | null;
  snippet: string | null;
};

export function isNotFoundAnswer(result: AskResult): boolean {
  return (
    result.answer.trim().toLowerCase().startsWith("i could not find this in your documents")
  );
}

function CitationChip({
  citation,
  onOpen,
}: {
  citation: Citation;
  onOpen: (target: ViewerTarget) => void;
}) {
  const label = citation.document_name ?? "A document";
  return (
    <button
      type="button"
      onClick={() =>
        citation.document_id !== null &&
        onOpen({
          documentId: citation.document_id,
          documentName: label,
          page: citation.page,
          snippet: citation.snippet,
        })
      }
      className="inline-flex items-center gap-1.5 rounded-full border border-line bg-bone/70 px-3 py-1 text-xs text-walnut transition-colors duration-[var(--motion-150)] hover:border-clay"
    >
      <span className="font-semibold">{label}</span>
      {citation.page !== null ? <span className="text-muted">page {citation.page}</span> : null}
    </button>
  );
}

/** The answer, then exactly how far it can be trusted. */
export function AnswerView({
  result,
  onOpenViewer,
}: {
  result: AskResult;
  onOpenViewer: (target: ViewerTarget) => void;
}) {
  const notFound = isNotFoundAnswer(result);

  return (
    <div className="flex flex-col gap-4">
      {result.needs_visual_verification ? (
        <p className="flex items-start gap-2 rounded-[var(--radius-control)] border border-amber/60 bg-bone/60 px-4 py-2.5 text-sm">
          <ScanLine aria-hidden className="mt-0.5 size-4 shrink-0 text-walnut" />
          <span>This came from a scan. Check the original before relying on it.</span>
        </p>
      ) : null}

      <div
        className={cn(
          "whitespace-pre-wrap text-[1.0625rem] leading-relaxed",
          notFound && "text-muted",
        )}
      >
        {result.answer}
      </div>

      {notFound ? (
        <div className="flex flex-col gap-1 text-sm text-muted">
          <p>Two things usually help:</p>
          <ul className="list-inside list-disc">
            <li>Add the document that holds the answer, if it is missing.</li>
            <li>Ask it another way, with a word you expect to see in the text.</li>
          </ul>
        </div>
      ) : result.grounded ? (
        <p className="flex items-center gap-2 text-sm">
          <Check aria-hidden className="size-4 text-sage" />
          Checked against your documents
        </p>
      ) : (
        <div className="flex flex-col gap-2">
          <p className="flex items-center gap-2 text-sm font-semibold">
            <AlertTriangle aria-hidden className="size-4 text-clay" />
            Couldn&apos;t verify this answer
          </p>
          {result.warnings.length > 0 ? (
            <ul className="list-inside list-disc text-sm text-muted">
              {result.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          ) : null}
        </div>
      )}

      {result.citations.length > 0 ? (
        <div className="flex flex-col gap-2">
          <h3 className="text-sm font-semibold">Sources</h3>
          <div className="flex flex-wrap gap-2">
            {result.citations.map((citation, index) => (
              <CitationChip
                key={`${citation.chunk_id ?? "chunk"}-${index}`}
                citation={citation}
                onOpen={onOpenViewer}
              />
            ))}
          </div>
        </div>
      ) : null}
    </div>
  );
}
