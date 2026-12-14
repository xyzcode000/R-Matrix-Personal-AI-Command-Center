"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { apiFetch, setTokenSource } from "@/lib/api/client";
import type { DevSessionInfo, SessionInfo } from "@/lib/api/types";
import { DEV_AUTO_SESSION_ENABLED } from "@/lib/config";

/**
 * The one place the app learns who it is. Replacing this provider with a real
 * login flow is the whole of docs/frontend/LOGIN_LATER.md step 2: no page knows
 * how the session was made.
 */

export type SessionStatus = "loading" | "ready" | "error" | "signed-out";

type SessionState = {
  status: SessionStatus;
  ownerId: number | null;
  expiresAt: string | null;
  /** The session came from the dev-only route. */
  devSession: boolean;
  error: string | null;
};

type SessionContextValue = SessionState & {
  refresh: () => Promise<void>;
  /** Retry after a failure; safe to call from a button. */
  retry: () => void;
};

const SessionContext = createContext<SessionContextValue | null>(null);

const INITIAL: SessionState = {
  status: "loading",
  ownerId: null,
  expiresAt: null,
  devSession: false,
  error: null,
};

type Established = {
  ownerId: number | null;
  expiresAt: string | null;
  csrfToken: string;
  devSession: boolean;
};

/**
 * One shared promise for the whole page.
 *
 * React Strict Mode runs effects twice in development; sharing the promise
 * means the dev-session POST happens once, not twice. A rejected promise is
 * cleared so a retry can try again.
 */
let establishPromise: Promise<Established> | null = null;

async function establish(): Promise<Established> {
  const current = await apiFetch<SessionInfo>("/api/v1/auth/session", {}, false);
  if (current.valid && current.csrf_token) {
    return {
      ownerId: current.owner_id ?? null,
      expiresAt: current.expires_at ?? null,
      csrfToken: current.csrf_token,
      devSession: false,
    };
  }

  if (!DEV_AUTO_SESSION_ENABLED) {
    throw new Error("Not signed in.");
  }

  const created = await apiFetch<DevSessionInfo>(
    "/api/v1/dev/session",
    { method: "POST" },
    false,
  );
  return {
    ownerId: null,
    expiresAt: created.expires_at,
    csrfToken: created.csrf_token,
    devSession: true,
  };
}

export function establishSession(): Promise<Established> {
  if (!establishPromise) {
    establishPromise = establish().catch((error: unknown) => {
      establishPromise = null;
      throw error;
    });
  }
  return establishPromise;
}

export function SessionProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<SessionState>(INITIAL);
  const csrfRef = useRef<string | null>(null);

  const applyEstablished = useCallback((established: Established) => {
    csrfRef.current = established.csrfToken;
    setState({
      status: "ready",
      ownerId: established.ownerId,
      expiresAt: established.expiresAt,
      devSession: established.devSession,
      error: null,
    });
  }, []);

  const load = useCallback(async () => {
    try {
      applyEstablished(await establishSession());
    } catch (error) {
      const message = error instanceof Error ? error.message : "The session failed.";
      setState({
        status: message === "Not signed in." ? "signed-out" : "error",
        ownerId: null,
        expiresAt: null,
        devSession: false,
        error: message,
      });
    }
  }, [applyEstablished]);

  const retry = useCallback(() => {
    establishPromise = null;
    setState((previous) => ({ ...previous, status: "loading", error: null }));
    void load();
  }, [load]);

  useEffect(() => {
    let active = true;
    setTokenSource({
      getToken: () => csrfRef.current,
      reestablish: async () => {
        establishPromise = null;
        try {
          const established = await establishSession();
          if (active) applyEstablished(established);
          return established.csrfToken;
        } catch {
          return null;
        }
      },
    });

    // The promise callbacks run after the effect body, so no state is set
    // synchronously while React is still committing this render.
    establishSession().then(
      (established) => {
        if (active) applyEstablished(established);
      },
      (error: unknown) => {
        if (!active) return;
        const message = error instanceof Error ? error.message : "The session failed.";
        setState({
          status: message === "Not signed in." ? "signed-out" : "error",
          ownerId: null,
          expiresAt: null,
          devSession: false,
          error: message,
        });
      },
    );

    return () => {
      active = false;
      setTokenSource(null);
    };
  }, [applyEstablished]);

  const value = useMemo<SessionContextValue>(
    () => ({ ...state, refresh: load, retry }),
    [state, load, retry],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionContextValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside SessionProvider");
  return value;
}
