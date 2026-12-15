"use client";

import { Plus } from "lucide-react";
import { useState } from "react";

import { ChatThread } from "@/components/chat/chat-thread";
import { ConversationList } from "@/components/chat/conversation-list";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/feedback";
import { useToast } from "@/components/ui/toast";
import { errorMessage } from "@/lib/api/client";
import type { Conversation } from "@/lib/api/types";
import { useConversations, useCreateConversation } from "@/lib/chat/hooks";
import { cn } from "@/lib/cn";
import { PAGE_SIZE } from "@/lib/config";

type ActiveChat = { id: number; title: string };

export function ChatScreen() {
  const [limit, setLimit] = useState(PAGE_SIZE);
  const [active, setActive] = useState<ActiveChat | null>(null);
  const toast = useToast();

  const conversationsQuery = useConversations(limit);
  const conversations = conversationsQuery.data ?? [];
  const create = useCreateConversation();

  const startNewChat = () => {
    if (create.isPending) return;
    create.mutate(undefined, {
      onSuccess: (created) => {
        setActive({ id: created.id, title: created.title });
      },
      onError: (error) => {
        toast.show(errorMessage(error), "error");
      },
    });
  };

  const moveSelection = (ids: number[]) => {
    if (active && ids.includes(active.id)) setActive(null);
  };

  const currentTitle = active
    ? (conversations.find((conversation) => conversation.id === active.id)?.title ??
      active.title)
    : "";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h1 tabIndex={-1} className="text-[2.25rem] leading-tight outline-none">
          Chat
        </h1>
        <Button onClick={startNewChat} loading={create.isPending}>
          <Plus aria-hidden className="size-4" />
          New chat
        </Button>
      </div>

      <div className="grid h-[calc(100dvh-13rem)] min-h-0 gap-6 lg:h-[calc(100dvh-11.5rem)] lg:grid-cols-[18rem_1fr]">
        <section
          aria-label="Conversations"
          className={cn(
            "min-h-0 min-w-0 flex-col",
            active ? "hidden lg:flex" : "flex",
          )}
        >
          <ConversationList
            conversations={conversations}
            limit={limit}
            activeId={active?.id ?? null}
            isLoading={conversationsQuery.isLoading}
            isFetching={conversationsQuery.isFetching}
            error={conversationsQuery.error}
            onSelect={(conversation: Conversation) =>
              setActive({ id: conversation.id, title: conversation.title })
            }
            onNewChat={startNewChat}
            onRetryLoad={() => void conversationsQuery.refetch()}
            onShowMore={() => setLimit((current) => current + PAGE_SIZE)}
            onDeleted={moveSelection}
          />
        </section>

        <section
          aria-label="Thread"
          className={cn(
            "min-h-0 min-w-0 flex-col lg:border-l lg:border-line lg:pl-6",
            active ? "flex" : "hidden lg:flex",
          )}
        >
          {active ? (
            <ChatThread
              key={active.id}
              conversationId={active.id}
              title={currentTitle}
              onBack={() => setActive(null)}
            />
          ) : (
            <div className="my-auto">
              <EmptyState
                title="Start a conversation"
                description="Your documents and approved memories are used automatically when they help."
              />
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
