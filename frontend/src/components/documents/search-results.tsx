"use client";

import type { SearchHit } from "@/lib/api/types";
import type { ViewerTarget } from "@/components/documents/answer-view";

function excerpt(content: string): string {
  const clean = content.replace(/\s+/g, " ").trim();
  return clean.length > 360 ? `${clean.slice(0, 357)}…` : clean;
}

/** Passages straight from the index. No model is involved in this answer. */
export function SearchResults({
  hits,
  onOpenViewer,
}: {
  hits: SearchHit[];
  onOpenViewer: (target: ViewerTarget) => void;
}) {
  if (hits.length === 0) {
    return (
      <p className="text-sm text-muted">
        No passage in these documents matches that wording. Try a word you expect
        to see in the text.
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        {hits.length === 1 ? "1 passage" : `${hits.length} passages`}, best match
        first. These are excerpts, not an answer.
      </p>
      <ul className="flex flex-col gap-2">
        {hits.map((hit) => (
          <li
            key={hit.chunk_id}
            className="rounded-[var(--radius-panel)] border border-line px-4 py-3"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2">
              <p className="text-sm font-semibold">
                {hit.document_name}
                {hit.page_number !== null ? (
                  <span className="font-normal text-muted"> · page {hit.page_number}</span>
                ) : null}
              </p>
              <button
                type="button"
                onClick={() =>
                  onOpenViewer({
                    documentId: hit.document_id,
                    documentName: hit.document_name,
                    page: hit.page_number,
                    snippet: hit.content,
                  })
                }
                className="text-sm text-clay underline decoration-line underline-offset-4 hover:decoration-clay"
              >
                Open
              </button>
            </div>
            <p className="mt-1.5 text-sm leading-relaxed text-walnut">
              {excerpt(hit.content)}
            </p>
            <p className="mt-1.5 text-xs text-muted">
              {hit.match_type === "both"
                ? "Matched by meaning and by word"
                : hit.match_type === "semantic"
                  ? "Matched by meaning"
                  : "Matched by word"}
              {hit.from_ocr ? " · read from a scan" : ""}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}
