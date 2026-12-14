"use client";

import { AlertCircle, Check, X } from "lucide-react";

import { IconButton } from "@/components/ui/button";
import { cn } from "@/lib/cn";
import { formatBytes } from "@/lib/format";
import type { UploadQueue } from "@/lib/documents/use-upload-queue";

/** Real progress from XMLHttpRequest, plus the reasons a file was refused. */
export function UploadProgress({
  queue,
}: {
  queue: Pick<UploadQueue, "rows" | "rejected" | "dismissRejection">;
}) {
  const { rows, rejected, dismissRejection } = queue;
  if (rows.length === 0 && rejected.length === 0) return null;

  return (
    <div className="flex flex-col gap-3" aria-live="polite">
      {rejected.length > 0 ? (
        <ul className="flex flex-col gap-1.5 rounded-[var(--radius-panel)] border border-clay/40 bg-bone/50 px-4 py-3">
          {rejected.map((item, index) => (
            <li key={`${item.file.name}-${index}`} className="flex items-start gap-2 text-sm">
              <AlertCircle aria-hidden className="mt-0.5 size-4 shrink-0 text-clay" />
              <span>
                <span className="font-semibold">{item.file.name}</span> was not added.{" "}
                {item.reason}
              </span>
              <IconButton
                label={`Dismiss ${item.file.name}`}
                className="ml-auto size-6"
                onClick={() => dismissRejection(index)}
              >
                <X aria-hidden className="size-3.5" />
              </IconButton>
            </li>
          ))}
        </ul>
      ) : null}

      {rows.length > 0 ? (
        <ul className="flex flex-col gap-2">
          {rows.map((row) => (
            <li
              key={row.key}
              className="rounded-[var(--radius-control)] border border-line bg-bone/40 px-4 py-2.5"
            >
              <div className="flex items-center justify-between gap-3 text-sm">
                <span className="truncate font-semibold">{row.name}</span>
                <span className="shrink-0 text-xs text-muted tabular">
                  {row.state === "accepted" ? (
                    <span className="inline-flex items-center gap-1 text-walnut">
                      <Check aria-hidden className="size-3.5" /> Added
                    </span>
                  ) : row.state === "error" ? (
                    <span className="inline-flex items-center gap-1 text-clay">
                      <AlertCircle aria-hidden className="size-3.5" /> Failed
                    </span>
                  ) : row.state === "waiting" ? (
                    "Waiting"
                  ) : (
                    `${row.percent}% of ${formatBytes(row.size)}`
                  )}
                </span>
              </div>
              <div
                role="progressbar"
                aria-label={`Uploading ${row.name}`}
                aria-valuemin={0}
                aria-valuemax={100}
                aria-valuenow={row.percent}
                className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-line"
              >
                <div
                  className={cn(
                    "h-full transition-[width] duration-[var(--motion-200)] ease-out",
                    row.state === "error" ? "bg-clay" : "bg-sage",
                  )}
                  style={{ width: `${row.state === "error" ? 100 : row.percent}%` }}
                />
              </div>
              {row.message ? (
                <p className="mt-1 text-xs text-clay">{row.message}</p>
              ) : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
