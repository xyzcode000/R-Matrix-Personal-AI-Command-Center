"use client";

import { lazy, Suspense } from "react";

// The markdown renderer (and react-markdown) is loaded on demand only.
const MarkdownRenderer = lazy(() =>
  import("@/components/chat/markdown-renderer").then((module) => ({
    default: module.MarkdownRenderer,
  })),
);

export function Markdown({ content }: { content: string }) {
  return (
    <Suspense fallback={<p className="whitespace-pre-line">{content}</p>}>
      <MarkdownRenderer content={content} />
    </Suspense>
  );
}
