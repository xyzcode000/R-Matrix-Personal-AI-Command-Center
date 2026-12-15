"use client";

import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

/**
 * Markdown for assistant replies.
 *
 * No raw HTML plugin is loaded: react-markdown drops raw HTML by default.
 * Links open only for http and https, in a new tab, with `noopener noreferrer`.
 * Markdown images are not loaded (no remote images); their alt text stays out
 * of the page.
 */
const components: Components = {
  a: ({ href, children }) => {
    if (href && /^https?:\/\//i.test(href)) {
      return (
        <a
          href={href}
          target="_blank"
          rel="noopener noreferrer"
          className="break-words text-clay underline underline-offset-4"
        >
          {children}
        </a>
      );
    }
    return <span>{children}</span>;
  },
  img: () => null,
  p: ({ children }) => <p className="mb-2 whitespace-pre-line last:mb-0">{children}</p>,
  h1: ({ children }) => (
    <p className="mb-2 mt-3 font-semibold first:mt-0">{children}</p>
  ),
  h2: ({ children }) => (
    <p className="mb-2 mt-3 font-semibold first:mt-0">{children}</p>
  ),
  h3: ({ children }) => (
    <p className="mb-2 mt-3 font-semibold first:mt-0">{children}</p>
  ),
  h4: ({ children }) => (
    <p className="mb-2 mt-3 font-semibold first:mt-0">{children}</p>
  ),
  h5: ({ children }) => (
    <p className="mb-2 mt-3 font-semibold first:mt-0">{children}</p>
  ),
  h6: ({ children }) => (
    <p className="mb-2 mt-3 font-semibold first:mt-0">{children}</p>
  ),
  ul: ({ children }) => <ul className="mb-2 list-disc pl-5 last:mb-0">{children}</ul>,
  ol: ({ children }) => <ol className="mb-2 list-decimal pl-5 last:mb-0">{children}</ol>,
  li: ({ children }) => <li className="mb-1 last:mb-0">{children}</li>,
  blockquote: ({ children }) => (
    <blockquote className="mb-2 border-l-2 border-line pl-3 text-muted last:mb-0">
      {children}
    </blockquote>
  ),
  code: ({ className, children }) => {
    const isBlock = /language-/.test(className ?? "");
    if (isBlock) return <code className={className}>{children}</code>;
    return (
      <code className="rounded-[4px] bg-bone px-1 py-0.5 text-[0.92em]">{children}</code>
    );
  },
  pre: ({ children }) => (
    <pre className="mb-2 overflow-x-auto rounded-[var(--radius-control)] border border-line bg-bone/60 p-3 text-xs last:mb-0">
      {children}
    </pre>
  ),
  table: ({ children }) => (
    <div className="mb-2 overflow-x-auto last:mb-0">
      <table className="w-full border-collapse text-left text-xs">{children}</table>
    </div>
  ),
  th: ({ children }) => (
    <th className="border-b border-line px-2 py-1 font-semibold">{children}</th>
  ),
  td: ({ children }) => <td className="border-b border-line px-2 py-1">{children}</td>,
  hr: () => <hr className="my-3 border-line" />,
};

export function MarkdownRenderer({ content }: { content: string }) {
  return (
    <div className="max-w-[68ch] break-words [overflow-wrap:anywhere]">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {content}
      </ReactMarkdown>
    </div>
  );
}
