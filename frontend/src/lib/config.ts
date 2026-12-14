/** Values that are the same everywhere in the app. */

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";

/** The owner name used in the greeting. One constant, not a hard-coded string. */
export const OWNER_NAME = "Rahil";
export const OWNER_FULL_NAME = "Rahil Wankhede";

/** Request timeout for the API client. */
export const API_TIMEOUT_MS = 30_000;

/**
 * Mirrors the backend limit: settings.max_file_size_mb defaults to 50 and
 * MAX_FILE_SIZE_MB is 50 in .env.example. A larger file is refused by the API.
 */
export const MAX_UPLOAD_BYTES = 50 * 1024 * 1024;

/** The extensions the backend extractor accepts. */
export const ALLOWED_UPLOAD_EXTENSIONS = [
  ".pdf",
  ".docx",
  ".txt",
  ".md",
  ".csv",
  ".xlsx",
  ".pptx",
  ".png",
  ".jpg",
  ".jpeg",
  ".gif",
  ".webp",
  ".tiff",
] as const;

export const PAGE_SIZE = 50;

/** Upload polling: every 2 s, backing off to 5 s after 30 s, stop after 5 min. */
export const UPLOAD_POLL_FAST_MS = 2_000;
export const UPLOAD_POLL_SLOW_MS = 5_000;
export const UPLOAD_POLL_SLOW_AFTER_MS = 30_000;
export const UPLOAD_POLL_GIVE_UP_MS = 5 * 60_000;

/** True only when the build is told that the API skips sign-in (dev session). */
export const DEV_AUTO_SESSION_ENABLED =
  process.env.NEXT_PUBLIC_DEV_AUTO_SESSION === "1";

/**
 * An answer runs on the local model, so it gets longer than the 30 s default.
 * The screen says so after 10 s instead of giving up.
 */
export const ASK_TIMEOUT_MS = 180_000;

/** Debounce for search and filter inputs. */
export const DEBOUNCE_MS = 300;
