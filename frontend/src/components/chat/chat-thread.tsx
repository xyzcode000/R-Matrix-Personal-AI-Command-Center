"use client";

import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowLeft,
  Copy,
  Loader2,
  RotateCw,
  Send,
  Square,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";

import { Markdown } from "@/components/chat/markdown";
import { Button, IconButton } from "@/components/ui/button";
import { EmptyState, ErrorState, Reference, Skeleton } from "@/components/ui/feedback";
import { useToast } from "@/components/ui/toast";
import { ApiError, errorMessage, errorReference } from "@/lib/api/client";
import { streamChatMessage } from "@/lib/api/chat";
import type { ChatMessage } from "@/lib/api/types";
import { useMessages } from "@/lib/chat/hooks";
import { cn } from "@/lib/cn";
import { queryKeys } from "@/lib/query/keys";
import { formatIstDateTime, formatIstTime } from "@/lib/time";

const MAX_MESSAGE = 32_000;
const COUNTER_FROM = 30_000;
const BUSY_MESSAGE = "The local model is busy or starting. Try again in a moment.";

type Turn = {
  userText: string;
  assistantText: string;
  phase: "streaming" | "error" | "stopped";
  error: { message: string; reference: string | null } | null;
  startedAt: number;
};

function MessageBubble({
  role,
  content,
  createdAt,
}: {
  role: ChatMessage["role"];
  content: string;
  createdAt: string | null;
}) {
  const toast = useToast();
  const isUser = role === "user";
  const label = isUser
    ? "You"
    : role === "assistant"
      ? "Assistant"
      : role === "system"
        ? "System"
        : "Tool";

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(content);
      toast.show("Copied to clipboard", "success");
    } catch {
      toast.show("Could not copy the message.", "error");
    }
  };

  return (
    <article
      data-role={role}
      className={cn("group flex max-w-full flex-col gap-1.5", isUser && "items-end")}
    >
      <div
        className={cn(
          "flex w-full items-center gap-2",
          isUser && "flex-row-reverse",
        )}
      >
        <span className="text-xs font-semibold text-muted">{label}</span>
        {createdAt ? (
          <time
            dateTime={createdAt}
            title={formatIstDateTime(createdAt)}
            className="text-xs text-muted tabular opacity-0 transition-opacity duration-[var(--motion-150)] group-hover:opacity-100 group-focus-within:opacity-100"
          >
            {formatIstTime(createdAt)}
          </time>
        ) : null}
        <IconButton label="Copy message" onClick={() => void copy()} className="size-7">
          <Copy aria-hidden className="size-3.5" />
        </IconButton>
      </div>
      {isUser ? (
        <div className="max-w-[85%] whitespace-pre-wrap rounded-[var(--radius-panel)] border border-line bg-bone/60 px-4 py-2.5 text-sm leading-relaxed">
          {content}
        </div>
      ) : (
        <div className="max-w-full text-sm leading-relaxed">
          <Markdown content={content} />
        </div>
      )}
    </article>
  );
}

function Thinking({ startedAt }: { startedAt: number }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => {
      setSeconds(Math.floor((Date.now() - startedAt) / 1000));
    }, 1000);
    return () => clearInterval(timer);
  }, [startedAt]);

  return (
    <p className="flex items-center gap-2 text-sm text-muted">
      <Loader2 aria-hidden className="size-4 animate-spin" />
      <span>Thinking</span>
      {seconds >= 3 ? <span className="tabular">{seconds} s</span> : null}
    </p>
  );
}

export function ChatThread({
  conversationId,
  title,
  onBack,
}: {
  conversationId: number;
  title: string;
  onBack: () => void;
}) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState("");
  const [turn, setTurn] = useState<Turn | null>(null);
  const [streaming, setStreaming] = useState(false);
  const [atBottom, setAtBottom] = useState(true);
  const scrollRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);
  const atBottomRef = useRef(true);

  const messagesQuery = useMessages(conversationId);
  const messages = messagesQuery.data ?? [];

  // Leaving the thread aborts any reply still streaming.
  useEffect(
    () => () => {
      abortRef.current?.abort();
    },
    [],
  );

  const streamingText = turn?.phase === "streaming" ? turn.assistantText : "";

  // Follow the newest token only while the reader is at the bottom.
  useEffect(() => {
    const element = scrollRef.current;
    if (!element || !atBottomRef.current) return;
    element.scrollTop = element.scrollHeight;
  }, [messages.length, turn?.userText, turn?.phase, streamingText]);

  const onScroll = () => {
    const element = scrollRef.current;
    if (!element) return;
    const near =
      element.scrollHeight - element.scrollTop - element.clientHeight < 48;
    atBottomRef.current = near;
    setAtBottom(near);
  };

  const jumpToLatest = () => {
    const element = scrollRef.current;
    if (!element) return;
    element.scrollTop = element.scrollHeight;
    atBottomRef.current = true;
    setAtBottom(true);
  };

  const send = useCallback(
    async (raw: string) => {
      const text = raw.trim();
      if (text === "" || streaming) return;

      const controller = new AbortController();
      abortRef.current = controller;
      setStreaming(true);
      setDraft("");
      setTurn({
        userText: text,
        assistantText: "",
        phase: "streaming",
        error: null,
        startedAt: Date.now(),
      });

      let accumulated = "";
      let failure: { message: string; reference: string | null } | null = null;

      try {
        for await (const event of streamChatMessage(conversationId, text, controller.signal)) {
          if (event.type === "data") {
            accumulated += event.data;
            setTurn((current) =>
              current ? { ...current, assistantText: accumulated } : current,
            );
          } else if (event.type === "done") {
            break;
          } else {
            failure = { message: event.message, reference: null };
            break;
          }
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          failure =
            error instanceof ApiError && error.status === 503
              ? { message: BUSY_MESSAGE, reference: error.correlationId }
              : { message: errorMessage(error), reference: errorReference(error) };
        }
      }

      abortRef.current = null;
      setStreaming(false);

      if (controller.signal.aborted) {
        setTurn((current) => (current ? { ...current, phase: "stopped" } : current));
        return;
      }

      if (failure) {
        setTurn((current) =>
          current ? { ...current, phase: "error", error: failure } : current,
        );
        // Keep the user's text in the box as well as in the thread.
        setDraft((current) => (current === "" ? text : current));
        return;
      }

      // Show the saved turn from the API, so the text matches what was stored.
      await Promise.all([
        queryClient.invalidateQueries({
          queryKey: queryKeys.conversations.messages(conversationId),
        }),
        queryClient.invalidateQueries({ queryKey: queryKeys.conversations.all() }),
      ]);
      setTurn(null);
    },
    [conversationId, queryClient, streaming],
  );

  const stop = () => {
    abortRef.current?.abort();
  };

  const retry = () => {
    if (!turn || turn.phase !== "error" || streaming) return;
    void send(turn.userText);
  };

  const hasContent = messages.length > 0 || turn !== null;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex items-center gap-2 border-b border-line pb-3">
        <Button variant="quiet" onClick={onBack} className="pl-0 lg:hidden">
          <ArrowLeft aria-hidden className="size-4" />
          All chats
        </Button>
        <h2 className="min-w-0 truncate font-display text-2xl leading-tight">{title}</h2>
      </div>

      {messagesQuery.isLoading ? (
        <div className="flex flex-col gap-4 py-6">
          <Skeleton lines={2} className="w-1/2" />
          <Skeleton lines={4} />
        </div>
      ) : messagesQuery.error && messages.length === 0 ? (
        <div className="py-6">
          <ErrorState
            message={errorMessage(messagesQuery.error)}
            reference={errorReference(messagesQuery.error)}
            onRetry={() => void messagesQuery.refetch()}
            offline={
              messagesQuery.error instanceof ApiError && messagesQuery.error.isOffline
            }
          />
        </div>
      ) : (
        <>
          <div className="relative min-h-0 flex-1">
            <div
              ref={scrollRef}
              onScroll={onScroll}
              role="region"
              aria-label="Messages"
              className="flex h-full flex-col gap-5 overflow-y-auto py-4 pr-1"
            >
              {!hasContent ? (
                <div className="my-auto">
                  <EmptyState
                    title="Start a conversation"
                    description="Your documents and approved memories are used automatically when they help."
                  />
                </div>
              ) : null}

              {messages.map((message) => (
                <MessageBubble
                  key={message.id}
                  role={message.role}
                  content={message.content}
                  createdAt={message.created_at}
                />
              ))}

              {turn ? (
                <>
                  <MessageBubble role="user" content={turn.userText} createdAt={null} />
                  <article
                    data-role="assistant"
                    data-turn-phase={turn.phase}
                    className="flex max-w-full flex-col gap-1.5"
                  >
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-muted">Assistant</span>
                    </div>

                    {turn.phase === "streaming" ? (
                      turn.assistantText === "" ? (
                        <Thinking startedAt={turn.startedAt} />
                      ) : (
                        <div className="max-w-full text-sm leading-relaxed">
                          <Markdown content={turn.assistantText} />
                        </div>
                      )
                    ) : null}

                    {turn.phase === "stopped" ? (
                      <>
                        {turn.assistantText === "" ? (
                          <p className="text-sm text-muted">Stopped before a reply arrived.</p>
                        ) : (
                          <div className="max-w-full text-sm leading-relaxed">
                            <Markdown content={turn.assistantText} />
                          </div>
                        )}
                        <p className="text-xs text-muted">Stopped</p>
                      </>
                    ) : null}

                    {turn.phase === "error" ? (
                      <div
                        role="alert"
                        className="flex flex-col items-start gap-2 rounded-[var(--radius-panel)] border border-clay/40 bg-bone/60 px-4 py-3"
                      >
                        <p className="text-sm">
                          {turn.error?.message ?? "Something went wrong. Try again."}
                        </p>
                        {turn.error?.reference ? (
                          <Reference value={turn.error.reference} />
                        ) : null}
                        <Button variant="secondary" onClick={retry}>
                          <RotateCw aria-hidden className="size-4" />
                          Retry
                        </Button>
                      </div>
                    ) : null}
                  </article>
                </>
              ) : null}
            </div>

            {!atBottom && hasContent ? (
              <div className="pointer-events-none absolute inset-x-0 bottom-3 flex justify-center">
                <Button
                  variant="secondary"
                  className="pointer-events-auto"
                  onClick={jumpToLatest}
                >
                  <ArrowDown aria-hidden className="size-4" />
                  Jump to latest
                </Button>
              </div>
            ) : null}
          </div>

          <form
            onSubmit={(event) => {
              event.preventDefault();
              void send(draft);
            }}
            className="flex flex-col gap-2 border-t border-line pt-3"
          >
            <label htmlFor="chat-input" className="sr-only">
              Message
            </label>
            <textarea
              id="chat-input"
              value={draft}
              maxLength={MAX_MESSAGE}
              rows={2}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={(event) => {
                if (
                  event.key === "Enter" &&
                  !event.shiftKey &&
                  !event.nativeEvent.isComposing
                ) {
                  event.preventDefault();
                  void send(draft);
                }
              }}
              placeholder="Write a message"
              className="w-full resize-none rounded-[var(--radius-control)] border border-line bg-bone/70 px-3 py-2 text-sm leading-relaxed text-walnut placeholder:text-muted focus-visible:border-clay"
            />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-xs text-muted tabular">
                {draft.length >= COUNTER_FROM
                  ? `${draft.length.toLocaleString("en-IN")} of 32,000 characters`
                  : ""}
              </p>
              <div className="flex items-center gap-2">
                {streaming ? (
                  <Button variant="secondary" onClick={stop}>
                    <Square aria-hidden className="size-3.5" />
                    Stop
                  </Button>
                ) : (
                  <Button type="submit" disabled={draft.trim() === ""}>
                    <Send aria-hidden className="size-4" />
                    Send
                  </Button>
                )}
              </div>
            </div>
          </form>
        </>
      )}
    </div>
  );
}
