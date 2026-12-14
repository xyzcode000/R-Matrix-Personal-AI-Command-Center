import { currentCsrfToken } from "@/lib/api/client";
import type { UploadAccepted } from "@/lib/api/types";
import {
  ALLOWED_UPLOAD_EXTENSIONS,
  API_BASE,
  MAX_UPLOAD_BYTES,
} from "@/lib/config";

/** Why a file was refused, in words the person can act on. */
export type UploadRejection = { file: File; reason: string };

export function fileExtensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot === -1 ? "" : name.slice(dot).toLowerCase();
}

/** Returns null when the file is acceptable, otherwise the reason. */
export function validateUploadFile(file: File): string | null {
  const extension = fileExtensionOf(file.name);
  if (!ALLOWED_UPLOAD_EXTENSIONS.includes(extension as never)) {
    return `${extension === "" ? "Files without an extension" : `${extension} files`} are not supported.`;
  }
  if (file.size === 0) return "This file is empty.";
  if (file.size > MAX_UPLOAD_BYTES) {
    const megabytes = Math.round(MAX_UPLOAD_BYTES / (1024 * 1024));
    return `This file is larger than ${megabytes} MB.`;
  }
  return null;
}

/** Split a drop or a picker into files that can go and files that cannot. */
export function partitionUploadFiles(files: File[]): {
  accepted: File[];
  rejected: UploadRejection[];
} {
  const accepted: File[] = [];
  const rejected: UploadRejection[] = [];
  for (const file of files) {
    const reason = validateUploadFile(file);
    if (reason) rejected.push({ file, reason });
    else accepted.push(file);
  }
  return { accepted, rejected };
}

export type UploadHandle = {
  promise: Promise<UploadAccepted>;
  abort: () => void;
};

/**
 * Upload one file with real progress.
 *
 * XMLHttpRequest is used on purpose: `fetch` cannot report upload progress.
 * The request mirrors the API contract (multipart field `file`, optional
 * `display_name`) and sends the CSRF header plus credentials.
 */
export function uploadDocumentFile(
  file: File,
  options: { displayName?: string; onProgress?: (percent: number) => void } = {},
): UploadHandle {
  const request = new XMLHttpRequest();
  const promise = new Promise<UploadAccepted>((resolve, reject) => {
    const form = new FormData();
    form.append("file", file, file.name);
    if (options.displayName && options.displayName.trim() !== "") {
      form.append("display_name", options.displayName.trim());
    }

    request.open("POST", `${API_BASE}/api/v1/documents/upload`);
    request.withCredentials = true;
    request.responseType = "text";
    const token = currentCsrfToken();
    if (token) request.setRequestHeader("X-CSRF-Token", token);

    request.upload.onprogress = (event) => {
      if (event.lengthComputable && options.onProgress) {
        options.onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };
    request.onerror = () => {
      reject(new Error(`Can't reach the R Matrix server at ${API_BASE}`));
    };
    request.onabort = () => reject(new Error("The upload was stopped."));
    request.onload = () => {
      const text = request.responseText;
      let parsed: unknown = null;
      try {
        parsed = text ? JSON.parse(text) : null;
      } catch {
        parsed = null;
      }
      if (request.status >= 200 && request.status < 300 && parsed) {
        resolve(parsed as UploadAccepted);
        return;
      }
      const message =
        parsed &&
        typeof parsed === "object" &&
        "error" in parsed &&
        parsed.error &&
        typeof parsed.error === "object" &&
        "message" in parsed.error &&
        typeof parsed.error.message === "string"
          ? parsed.error.message
          : `The server refused the upload (${request.status}).`;
      reject(new Error(message));
    };

    request.send(form);
  });

  return { promise, abort: () => request.abort() };
}
