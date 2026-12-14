"use client";

import { AlertTriangle, Loader2, RefreshCw } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/cn";

export function Spinner({ label = "Working" }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-2 text-sm text-muted">
      <Loader2 aria-hidden className="size-4 animate-spin" />
      <span>{label}</span>
    </span>
  );
}

export function Skeleton({
  className,
  lines = 3,
}: {
  className?: string;
  lines?: number;
}) {
  return (
    <div className={cn("flex flex-col gap-2", className)} aria-hidden>
      {Array.from({ length: lines }).map((_, index) => (
        <div
          key={index}
          className="skeleton-shimmer h-4 rounded-[4px]"
          style={{ width: `${100 - index * 12}%` }}
        />
      ))}
    </div>
  );
}

export function EmptyState({
  title,
  description,
  action,
}: {
  title: string;
  description: string;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-start gap-3 rounded-[var(--radius-panel)] border border-dashed border-line px-6 py-10">
      <h2 className="font-display text-2xl">{title}</h2>
      <p className="max-w-[68ch] text-sm text-muted">{description}</p>
      {action}
    </div>
  );
}

export function ErrorState({
  message,
  reference,
  onRetry,
  retryLabel = "Try again",
  offline = false,
}: {
  message: string;
  reference?: string | null;
  onRetry?: () => void;
  retryLabel?: string;
  offline?: boolean;
}) {
  return (
    <div
      role="alert"
      className="flex flex-col items-start gap-3 rounded-[var(--radius-panel)] border border-clay/40 bg-bone/50 px-6 py-6"
    >
      <div className="flex items-center gap-2">
        <AlertTriangle aria-hidden className="size-4 text-clay" />
        <p className="font-semibold text-walnut">
          {offline
            ? "Can't reach the R Matrix server. Check that it's running."
            : "That did not work."}
        </p>
      </div>
      <p className="max-w-[68ch] text-sm text-walnut">{message}</p>
      {reference ? (
        <Reference value={reference} />
      ) : null}
      {onRetry ? (
        <Button variant="secondary" onClick={onRetry}>
          <RefreshCw aria-hidden className="size-4" />
          {retryLabel}
        </Button>
      ) : null}
    </div>
  );
}

/** The correlation id of a failure, small and copyable. */
export function Reference({ value }: { value: string }) {
  return (
    <p className="text-xs text-muted">
      Reference{" "}
      <code className="select-all rounded-[4px] bg-bone px-1.5 py-0.5 tabular">{value}</code>
    </p>
  );
}
