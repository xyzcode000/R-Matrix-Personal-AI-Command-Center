import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));

/** frontend/ */
export const FRONTEND_DIR = path.resolve(here, "..", "..");
/** backend/ */
export const BACKEND_DIR = path.resolve(FRONTEND_DIR, "..", "backend");
/** The python that runs the backend under test. */
export const PYTHON = path.join(BACKEND_DIR, ".venv", "Scripts", "python.exe");

export const API_PORT = 8100;
export const WEB_PORT = 3100;
export const API_ORIGIN = `http://localhost:${API_PORT}`;
export const WEB_ORIGIN = `http://localhost:${WEB_PORT}`;

/** Demo data is fictional and lives only in the temporary database. */
export const DEMO_OWNER = { displayName: "Test Owner", username: "e2e-owner" };
