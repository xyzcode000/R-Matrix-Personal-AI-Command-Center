"use client";

import { Search, Sparkles } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { AnswerView, type ViewerTarget } from "@/components/documents/answer-view";
import { SearchResults } from "@/components/documents/search-results";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Checkbox, Field } from "@/components/ui/field";
import { ErrorState, Skeleton } from "@/components/ui/feedback";
import { ApiError, errorMessage, errorReference } from "@/lib/api/client";
import { askDocuments, searchDocumentChunks } from "@/lib/api/documents";
import type { AskResult, DocumentItem, SearchHit } from "@/lib/api/types";
import { cn } from "@/lib/cn";
import { ASK_TIMEOUT_MS } from "@/lib/config";

type Mode = "answer" | "search";

type Entry = {
  key: number;
  question: string;
  mode: Mode;
  result?: AskResult;
  hits?: SearchHit[];
  error?: { message: string; reference: string | null };
};

const MAX_QUESTION = 1000;
const MAX_ENTRIES = 10;
const SLOW_NOTE_AFTER_MS = 10_000;

function messageFor(error: unknown): string {
  if (error instanceof ApiError && error.status === 503) {
    return "The local model is busy or starting. Try again in a moment.";
  }
  return errorMessage(error);
}

export function AskPanel({
  documents,
  onOpenViewer,
}: {
  documents: DocumentItem[];
  onOpenViewer: (target: ViewerTarget) => void;
}) {
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<Mode>("answer");
  const [scopeIds, setScopeIds] = useState<number[]>([]);
  const [scopeOpen, setScopeOpen] = useState(false);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [pending, setPending] = useState<{ question: string; mode: Mode } | null>(null);
  const [slow, setSlow] = useState(false);
  const nextKey = useRef(1);
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  // The text area grows to four lines and then scrolls.
  useEffect(() => {
    const textarea = textareaRef.current;
    if (!textarea) return;
    textarea.style.height = "auto";
    textarea.style.height = `${Math.min(textarea.scrollHeight, 4 * 26 + 20)}px`;
  }, [question]);

  // "/" anywhere on the page puts the cursor in the box.
  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.metaKey || event.ctrlKey || event.altKey) return;
      const target = event.target as HTMLElement | null;
      if (target) {
        const tag = target.tagName;
        if (
          tag === "INPUT" ||
          tag === "TEXTAREA" ||
          tag === "SELECT" ||
          target.isContentEditable ||
          target.closest("dialog[open]")
        ) {
          return;
        }
      }
      event.preventDefault();
      textareaRef.current?.focus();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const pushEntry = useCallback((entry: Omit<Entry, "key">) => {
    const key = nextKey.current++;
    setEntries((current) => [...current, { ...entry, key }].slice(-MAX_ENTRIES));
  }, []);

  const searchInScope = useCallback(
    async (text: string): Promise<SearchHit[]> => {
      if (scopeIds.length === 0) {
        return searchDocumentChunks({ query: text, limit: 10 });
      }
      if (scopeIds.length === 1) {
        return searchDocumentChunks({
          query: text,
          document_id: scopeIds[0],
          limit: 10,
        });
      }
      // The search endpoint takes one document at a time, so a scope of many
      // documents is searched document by document and merged.
      const groups = await Promise.all(
        scopeIds.map((id) =>
          searchDocumentChunks({ query: text, document_id: id, limit: 5 }),
        ),
      );
      return groups
        .flat()
        .sort((left, right) => right.score - left.score)
        .slice(0, 10);
    },
    [scopeIds],
  );

  const ask = useCallback(async () => {
    const text = question.trim();
    if (text === "" || pending) return;
    const usedMode = mode;
    setPending({ question: text, mode: usedMode });
    setSlow(false);
    const slowTimer = setTimeout(() => setSlow(true), SLOW_NOTE_AFTER_MS);

    try {
      if (usedMode === "answer") {
        const result = await askDocuments(
          { question: text, document_ids: scopeIds },
          AbortSignal.timeout(ASK_TIMEOUT_MS),
        );
        pushEntry({ question: text, mode: usedMode, result });
      } else {
        const hits = await searchInScope(text);
        pushEntry({ question: text, mode: usedMode, hits });
      }
      setQuestion("");
    } catch (error) {
      pushEntry({
        question: text,
        mode: usedMode,
        error: { message: messageFor(error), reference: errorReference(error) },
      });
    } finally {
      clearTimeout(slowTimer);
      setSlow(false);
      setPending(null);
    }
  }, [pending, pushEntry, question, mode, scopeIds, searchInScope]);

  const scopeLabel =
    scopeIds.length === 0
      ? "All documents"
      : scopeIds.length === 1
        ? documents.find((document) => document.id === scopeIds[0])?.display_name ??
          "1 document"
        : `${scopeIds.length} documents`;

  return (
    <section aria-labelledby="ask-title" className="flex flex-col gap-4">
      <h2 id="ask-title" className="font-display text-2xl leading-tight">
        Ask your documents
      </h2>

      <form
        onSubmit={(event) => {
          event.preventDefault();
          void ask();
        }}
        className="flex flex-col gap-3 rounded-[var(--radius-panel)] border border-line bg-bone/40 p-4"
      >
        <Field
          label="Your question"
          htmlFor="ask-input"
          hint="Enter asks, Shift and Enter starts a new line."
        >
          <textarea
            id="ask-input"
            ref={textareaRef}
            value={question}
            maxLength={MAX_QUESTION}
            rows={2}
            onChange={(event) => setQuestion(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                void ask();
              }
            }}
            placeholder="How much did I pay for the electricity bill in November?"
            className="w-full resize-none rounded-[var(--radius-control)] border border-line bg-bone/70 px-3 py-2 text-sm leading-[1.6] text-walnut placeholder:text-muted focus-visible:border-clay"
          />
        </Field>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <div role="group" aria-label="Mode" className="flex rounded-full border border-line p-0.5">
              <button
                type="button"
                aria-pressed={mode === "answer"}
                onClick={() => setMode("answer")}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm transition-colors duration-[var(--motion-150)]",
                  mode === "answer"
                    ? "bg-walnut text-on-dark"
                    : "text-walnut hover:bg-bone/70",
                )}
              >
                <Sparkles aria-hidden className="size-3.5" />
                Answer
              </button>
              <button
                type="button"
                aria-pressed={mode === "search"}
                onClick={() => setMode("search")}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full px-3 py-1.5 text-sm transition-colors duration-[var(--motion-150)]",
                  mode === "search"
                    ? "bg-walnut text-on-dark"
                    : "text-walnut hover:bg-bone/70",
                )}
              >
                <Search aria-hidden className="size-3.5" />
                Find passages
              </button>
            </div>

            <Button
              variant="secondary"
              aria-label={`Scope: ${scopeLabel}`}
              onClick={() => setScopeOpen(true)}
            >
              {scopeLabel}
            </Button>
          </div>

          <div className="flex items-center gap-2">
            {entries.length > 0 ? (
              <Button variant="quiet" onClick={() => setEntries([])}>
                Clear
              </Button>
            ) : null}
            <Button type="submit" loading={pending !== null} disabled={question.trim() === ""}>
              {mode === "answer" ? "Ask" : "Find"}
            </Button>
          </div>
        </div>
      </form>

      <div className="flex flex-col gap-6">
        {entries.map((entry) => (
          <article key={entry.key} className="flex flex-col gap-3 border-t border-line pt-5">
            <div className="flex flex-col gap-1">
              <p className="text-xs text-muted">
                {entry.mode === "answer" ? "Asked" : "Searched"}
              </p>
              <h3 className="text-[1.0625rem] font-semibold">{entry.question}</h3>
            </div>

            {entry.result ? (
              <AnswerView result={entry.result} onOpenViewer={onOpenViewer} />
            ) : null}

            {entry.hits ? (
              <SearchResults hits={entry.hits} onOpenViewer={onOpenViewer} />
            ) : null}

            {entry.error ? (
              <ErrorState
                message={entry.error.message}
                reference={entry.error.reference}
                onRetry={() => {
                  setQuestion(entry.question);
                  textareaRef.current?.focus();
                }}
                retryLabel="Put it back in the box"
              />
            ) : null}
          </article>
        ))}

        {pending ? (
          <div className="flex flex-col gap-3 border-t border-line pt-5" role="status">
            <p className="text-sm font-semibold">
              {pending.mode === "answer" ? "Asking your documents" : "Searching your documents"}
            </p>
            <Skeleton lines={3} />
            {slow ? (
              <p className="text-sm text-muted">
                The local model is slow to start. This can take a moment.
              </p>
            ) : null}
          </div>
        ) : null}

        {entries.length === 0 && !pending ? (
          <p className="text-sm text-muted">
            Answers come from your own files, and every one names the page it came
            from. Press / to start typing.
          </p>
        ) : null}
      </div>

      <Dialog
        open={scopeOpen}
        onClose={() => setScopeOpen(false)}
        title="Choose documents"
        description={
          documents.length === 0
            ? "There are no documents yet, so a question searches everything."
            : "Leave every box empty to search all documents."
        }
        footer={
          <>
            <Button variant="secondary" onClick={() => setScopeIds([])}>
              All documents
            </Button>
            <Button onClick={() => setScopeOpen(false)}>Done</Button>
          </>
        }
      >
        <div className="flex max-h-80 flex-col gap-2 overflow-y-auto">
          {documents.map((document) => {
            const checked = scopeIds.includes(document.id);
            return (
              <Checkbox
                key={document.id}
                label={document.display_name}
                checked={checked}
                onChange={(event) => {
                  setScopeIds((current) =>
                    event.target.checked
                      ? [...current, document.id]
                      : current.filter((id) => id !== document.id),
                  );
                }}
              />
            );
          })}
        </div>
        {scopeIds.length > 0 ? (
          <p className="text-xs text-muted tabular">{scopeIds.length} selected.</p>
        ) : null}
      </Dialog>
    </section>
  );
}
