import { API_BASE, API_TIMEOUT_MS } from "@/lib/config";

/** Every API error arrives as `{"error": {code, message, correlation_id}}`. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly correlationId: string | null;

  constructor(
    status: number,
    code: string,
    message: string,
    correlationId: string | null = null,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.correlationId = correlationId;
  }

  /** The server never answered (backend down, network off, timeout). */
  get isOffline(): boolean {
    return this.status === 0;
  }

  get isModelBusy(): boolean {
    return this.status === 503;
  }
}

const WRITE_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);

type TokenSource = {
  /** The CSRF token for the current session, kept in memory only. */
  getToken: () => string | null;
  /** Re-establish the session once; returns the new token, or null. */
  reestablish: () => Promise<string | null>;
};

let tokenSource: TokenSource | null = null;
let refreshInFlight: Promise<string | null> | null = null;

export function setTokenSource(source: TokenSource | null): void {
  tokenSource = source;
}

export function currentCsrfToken(): string | null {
  return tokenSource?.getToken() ?? null;
}

/** Re-establish the session once; returns the new CSRF token, or null. */
export function reestablishSessionOnce(): Promise<string | null> {
  return refreshOnce();
}

async function refreshOnce(): Promise<string | null> {
  if (!tokenSource) return null;
  if (!refreshInFlight) {
    refreshInFlight = tokenSource
      .reestablish()
      .catch(() => null)
      .finally(() => {
        refreshInFlight = null;
      });
  }
  return refreshInFlight;
}

export async function errorFromResponse(response: Response): Promise<ApiError> {
  let code = "http_error";
  let message = `The server answered ${response.status}.`;
  let correlationId: string | null = null;
  try {
    const body = (await response.json()) as {
      error?: { code?: string; message?: string; correlation_id?: string };
    };
    if (body.error) {
      code = body.error.code ?? code;
      message = body.error.message ?? message;
      correlationId = body.error.correlation_id ?? null;
    }
  } catch {
    // A body that is not JSON keeps the generic message above.
  }
  return new ApiError(response.status, code, message, correlationId);
}

export type ApiRequestInit = Omit<RequestInit, "body"> & {
  body?: BodyInit | Record<string, unknown> | unknown[] | null;
};

/**
 * One call to the API.
 *
 * Sends credentials, adds the CSRF header to writes, maps the error envelope,
 * and re-establishes the session once on 401 or `csrf_failed` before retrying
 * the call once. A second failure is returned to the caller.
 */
export async function apiFetch<T>(
  path: string,
  init: ApiRequestInit = {},
  allowRetry = true,
): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/json");

  let body = init.body as BodyInit | null | undefined;
  if (
    init.body !== undefined &&
    init.body !== null &&
    typeof init.body === "object" &&
    !(init.body instanceof FormData) &&
    !(init.body instanceof Blob) &&
    !(init.body instanceof URLSearchParams) &&
    !(init.body instanceof ArrayBuffer)
  ) {
    body = JSON.stringify(init.body);
    if (!headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  }

  if (WRITE_METHODS.has(method)) {
    const token = currentCsrfToken();
    if (token) headers.set("X-CSRF-Token", token);
  }

  const signal =
    init.signal ?? AbortSignal.timeout(API_TIMEOUT_MS);

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...init,
      body,
      headers,
      method,
      credentials: "include",
      cache: "no-store",
      signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "TimeoutError") {
      throw new ApiError(
        0,
        "timeout",
        "The server took too long to answer. Check that it is running, then try again.",
      );
    }
    throw new ApiError(
      0,
      "network_error",
      `Can't reach the R Matrix server at ${API_BASE.replace(/^https?:\/\//, "")}.`,
    );
  }

  if (!response.ok) {
    const error = await errorFromResponse(response);
    if (allowRetry && (error.status === 401 || error.code === "csrf_failed")) {
      const token = await refreshOnce();
      if (token) return apiFetch<T>(path, init, false);
    }
    throw error;
  }

  if (response.status === 204) return undefined as T;
  const text = await response.text();
  if (text === "") return undefined as T;
  return JSON.parse(text) as T;
}

/** The plain message a screen shows for any thrown value. */
export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "Something went wrong. Try again.";
}

export function errorReference(error: unknown): string | null {
  return error instanceof ApiError ? error.correlationId : null;
}
