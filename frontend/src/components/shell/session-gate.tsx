"use client";

import type { ReactNode } from "react";

import { ErrorState, Skeleton, Spinner } from "@/components/ui/feedback";
import { useSession } from "@/lib/session/session-provider";

/**
 * Nothing inside the app renders before there is a session, because every
 * request would answer 401. The three states below are the real ones.
 */
export function SessionGate({ children }: { children: ReactNode }) {
  const { status, error, retry } = useSession();

  if (status === "loading") {
    return (
      <div className="flex flex-col gap-4">
        <Skeleton lines={1} className="w-40" />
        <div className="flex items-center gap-2">
          <Spinner label="Opening your workspace" />
        </div>
        <Skeleton lines={4} />
      </div>
    );
  }

  if (status === "signed-out") {
    return (
      <ErrorState
        message="You are not signed in, and this build has no sign-in screen yet."
        onRetry={retry}
        retryLabel="Try again"
      />
    );
  }

  if (status === "error") {
    return (
      <ErrorState
        message={error ?? "The session could not be established."}
        onRetry={retry}
        offline
      />
    );
  }

  return <>{children}</>;
}
