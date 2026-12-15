"use client";

import { useMemo, useRef, useState } from "react";

import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/dialog";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/feedback";
import { SelectionBar } from "@/components/ui/primitives";
import { useToast } from "@/components/ui/toast";
import { ApiError, errorMessage, errorReference } from "@/lib/api/client";
import type { Conversation } from "@/lib/api/types";
import { cn } from "@/lib/cn";
import { useBulkDeleteConversations } from "@/lib/chat/hooks";
import { formatCount } from "@/lib/format";
import { formatIstDateTime } from "@/lib/time";

export function ConversationList({
  conversations,
  limit,
  activeId,
  isLoading,
  isFetching,
  error,
  onSelect,
  onNewChat,
  onRetryLoad,
  onShowMore,
  onDeleted,
}: {
  conversations: Conversation[];
  limit: number;
  activeId: number | null;
  isLoading: boolean;
  isFetching: boolean;
  error: unknown;
  onSelect: (conversation: Conversation) => void;
  onNewChat: () => void;
  onRetryLoad: () => void;
  onShowMore: () => void;
  onDeleted: (ids: number[]) => void;
}) {
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);
  const [pendingDelete, setPendingDelete] = useState<Conversation[] | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const anchorIndex = useRef<number | null>(null);
  const toast = useToast();
  const remove = useBulkDeleteConversations();

  const ordered = useMemo(() => conversations, [conversations]);

  const toggleRow = (index: number, id: number, extendRange: boolean) => {
    if (extendRange && anchorIndex.current !== null) {
      const start = Math.min(anchorIndex.current, index);
      const end = Math.max(anchorIndex.current, index);
      const range = ordered.slice(start, end + 1).map((conversation) => conversation.id);
      setSelected((current) => Array.from(new Set([...current, ...range])));
      return;
    }
    anchorIndex.current = index;
    setSelected((current) =>
      current.includes(id)
        ? current.filter((value) => value !== id)
        : [...current, id],
    );
  };

  const stopSelecting = () => {
    setSelecting(false);
    setSelected([]);
    anchorIndex.current = null;
  };

  const confirmDelete = () => {
    const targets = pendingDelete ?? [];
    const ids = targets.map((conversation) => conversation.id);
    const count = ids.length;
    if (count === 0) return;
    remove.mutate(ids, {
      onSuccess: (result) => {
        const deletedCount = result?.deleted?.length ?? count;
        toast.show(
          deletedCount === 1 ? "Deleted 1 chat" : `Deleted ${deletedCount} chats`,
          "success",
        );
        onDeleted(ids);
        setPendingDelete(null);
        setConfirmOpen(false);
        stopSelecting();
      },
      onError: (cause) => {
        toast.show(errorMessage(cause), "error");
        setConfirmOpen(false);
      },
    });
  };

  const pendingNames = (pendingDelete ?? []).slice(0, 3).map((conversation) => conversation.title);
  const pendingExtra = (pendingDelete?.length ?? 0) - pendingNames.length;

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <div className="flex items-center justify-between gap-2">
        <p className="text-xs text-muted tabular">
          {conversations.length === 0
            ? "No chats loaded"
            : `${formatCount(conversations.length, "chat")} loaded`}
        </p>
        {conversations.length > 0 ? (
          <Button
            variant="secondary"
            className="px-3 py-1.5"
            onClick={selecting ? stopSelecting : () => setSelecting(true)}
          >
            {selecting ? "Done" : "Select"}
          </Button>
        ) : null}
      </div>

      {selecting ? (
        <div className="flex items-center justify-between gap-2 rounded-[var(--radius-control)] border border-line bg-bone/40 px-3 py-2">
          <label className="flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              className="size-4 accent-[var(--color-clay)]"
              checked={
                ordered.length > 0 &&
                ordered.every((conversation) => selected.includes(conversation.id))
              }
              onChange={(event) => {
                setSelected(
                  event.target.checked
                    ? ordered.map((conversation) => conversation.id)
                    : [],
                );
                anchorIndex.current = null;
              }}
            />
            Select all loaded
          </label>
          <p className="hidden text-xs text-muted sm:block">Shift-click for a range.</p>
        </div>
      ) : null}

      {isLoading ? (
        <div className="flex flex-col gap-3">
          <Skeleton lines={1} className="w-2/3" />
          <Skeleton lines={5} />
        </div>
      ) : error && conversations.length === 0 ? (
        <ErrorState
          message={errorMessage(error)}
          reference={errorReference(error)}
          onRetry={onRetryLoad}
          offline={error instanceof ApiError && error.isOffline}
        />
      ) : conversations.length === 0 ? (
        <EmptyState
          title="Start a conversation"
          description="Your documents and approved memories are used automatically when they help."
          action={<Button onClick={onNewChat}>New chat</Button>}
        />
      ) : (
        <ul aria-busy={isFetching} className="flex min-h-0 flex-1 flex-col overflow-y-auto">
          {ordered.map((conversation, index) => {
            const isSelected = selected.includes(conversation.id);
            const isActive = activeId === conversation.id;
            return (
              <li
                key={conversation.id}
                className={cn(
                  "border-b border-line",
                  isSelected && "bg-bone/40",
                  isActive && !isSelected && "bg-bone/50",
                )}
              >
                <div className="flex items-start gap-2 py-3">
                  {selecting ? (
                    <input
                      type="checkbox"
                      aria-label={`Select ${conversation.title}`}
                      className="mt-1 size-4 shrink-0 accent-[var(--color-clay)]"
                      checked={isSelected}
                      onClick={(event) => toggleRow(index, conversation.id, event.shiftKey)}
                      onChange={() => undefined}
                    />
                  ) : null}
                  <button
                    type="button"
                    onClick={() => onSelect(conversation)}
                    aria-current={isActive ? "true" : undefined}
                    className="flex min-w-0 flex-1 flex-col gap-0.5 text-left"
                  >
                    <span
                      className={cn(
                        "truncate text-sm",
                        isActive ? "font-semibold" : "font-normal",
                      )}
                    >
                      {conversation.title}
                    </span>
                    <span className="flex flex-wrap gap-x-2 text-xs text-muted tabular">
                      <span>{formatCount(conversation.message_count ?? 0, "message")}</span>
                      <span>{formatIstDateTime(conversation.last_message_at ?? conversation.created_at)}</span>
                    </span>
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {conversations.length >= limit ? (
        <div>
          <Button variant="secondary" onClick={onShowMore} loading={isFetching && !isLoading}>
            Show more
          </Button>
        </div>
      ) : null}

      {selecting && selected.length > 0 ? (
        <SelectionBar count={selected.length}>
          <Button variant="secondary" onClick={stopSelecting}>
            Cancel
          </Button>
          <Button
            onClick={() => {
              setPendingDelete(
                ordered.filter((conversation) => selected.includes(conversation.id)),
              );
              setConfirmOpen(true);
            }}
          >
            Delete {selected.length === 1 ? "1 chat" : `${selected.length} chats`}
          </Button>
        </SelectionBar>
      ) : null}

      <ConfirmDialog
        open={confirmOpen}
        title={
          (pendingDelete?.length ?? 0) === 1
            ? "Delete 1 chat?"
            : `Delete ${pendingDelete?.length ?? 0} chats?`
        }
        description={
          pendingNames.length > 0
            ? `${pendingNames.join(", ")}${pendingExtra > 0 ? ` and ${pendingExtra} more` : ""}.`
            : undefined
        }
        confirmLabel={
          (pendingDelete?.length ?? 0) === 1 ? "Delete" : `Delete ${pendingDelete?.length ?? 0}`
        }
        onConfirm={confirmDelete}
        onClose={() => {
          setConfirmOpen(false);
          setPendingDelete(null);
        }}
        pending={remove.isPending}
      >
        <p className="text-sm text-walnut">
          This permanently deletes the chats and every message in them. This can&apos;t
          be undone.
        </p>
        <p className="text-sm text-walnut">
          Memories that were saved from these chats are kept.
        </p>
      </ConfirmDialog>
    </div>
  );
}
