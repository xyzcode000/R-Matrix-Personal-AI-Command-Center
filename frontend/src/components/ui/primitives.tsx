"use client";

import { useId, useRef, type KeyboardEvent, type ReactNode } from "react";

import { cn } from "@/lib/cn";

type ChipTone = "neutral" | "ready" | "attention" | "problem";

const DOT: Record<ChipTone, string> = {
  neutral: "bg-muted",
  ready: "bg-sage",
  attention: "bg-amber",
  problem: "bg-clay",
};

/** A small word with a dot. The word always carries the meaning, not the dot. */
export function Chip({
  children,
  tone = "neutral",
  className,
}: {
  children: ReactNode;
  tone?: ChipTone;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border border-line bg-bone/60 px-2.5 py-0.5 text-xs text-walnut",
        className,
      )}
    >
      <span aria-hidden className={cn("size-1.5 rounded-full", DOT[tone])} />
      {children}
    </span>
  );
}

export type TabItem = { id: string; label: ReactNode; badge?: number };

/** A tab list with the keyboard pattern from the ARIA practices. */
export function Tabs({
  items,
  active,
  onChange,
  label,
}: {
  items: TabItem[];
  active: string;
  onChange: (id: string) => void;
  label: string;
}) {
  const baseId = useId();
  const refs = useRef(new Map<string, HTMLButtonElement>());

  const move = (direction: 1 | -1) => {
    const index = items.findIndex((item) => item.id === active);
    if (index === -1) return;
    const next = items[(index + direction + items.length) % items.length];
    if (!next) return;
    onChange(next.id);
    refs.current.get(next.id)?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.key === "ArrowRight") {
      event.preventDefault();
      move(1);
    } else if (event.key === "ArrowLeft") {
      event.preventDefault();
      move(-1);
    } else if (event.key === "Home") {
      event.preventDefault();
      const first = items[0];
      if (first) {
        onChange(first.id);
        refs.current.get(first.id)?.focus();
      }
    } else if (event.key === "End") {
      event.preventDefault();
      const last = items[items.length - 1];
      if (last) {
        onChange(last.id);
        refs.current.get(last.id)?.focus();
      }
    }
  };

  return (
    <div
      role="tablist"
      aria-label={label}
      onKeyDown={onKeyDown}
      className="flex flex-wrap items-center gap-6 border-b border-line"
    >
      {items.map((item) => {
        const selected = item.id === active;
        return (
          <button
            key={item.id}
            ref={(node) => {
              if (node) refs.current.set(item.id, node);
              else refs.current.delete(item.id);
            }}
            id={`${baseId}-${item.id}`}
            role="tab"
            type="button"
            aria-selected={selected}
            tabIndex={selected ? 0 : -1}
            onClick={() => onChange(item.id)}
            className={cn(
              "-mb-px border-b-2 px-0.5 pb-2.5 pt-1 text-sm transition-colors duration-[var(--motion-150)]",
              selected
                ? "border-clay font-semibold text-walnut"
                : "border-transparent text-muted hover:text-walnut",
            )}
          >
            {item.label}
            {typeof item.badge === "number" ? (
              <span className="ml-2 rounded-full bg-bone px-1.5 py-0.5 text-xs tabular text-walnut">
                {item.badge}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="rounded-[4px] border border-line bg-bone px-1.5 py-0.5 text-xs text-muted">
      {children}
    </kbd>
  );
}

/** The sticky bar shown while rows are selected. */
export function SelectionBar({
  count,
  children,
}: {
  count: number;
  children: ReactNode;
}) {
  return (
    <div
      role="region"
      aria-label="Selection"
      className="sticky bottom-0 z-30 -mx-1 mt-6 flex flex-wrap items-center justify-between gap-3 rounded-[var(--radius-panel)] border border-line bg-bone px-4 py-3"
    >
      <p className="text-sm font-semibold tabular">{count} selected</p>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  );
}
