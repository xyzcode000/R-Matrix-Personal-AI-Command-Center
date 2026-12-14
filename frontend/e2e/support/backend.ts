import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import {
  API_ORIGIN,
  API_PORT,
  BACKEND_DIR,
  DEMO_OWNER,
  PYTHON,
  WEB_ORIGIN,
} from "./config.ts";

export type RunningBackend = {
  baseUrl: string;
  workDir: string;
  databasePath: string;
  storageDir: string;
  logFile: string;
  stop: () => Promise<void>;
};

function childEnv(extra: Record<string, string>): NodeJS.ProcessEnv {
  return {
    ...process.env,
    TELEGRAM_BOT_TOKEN: "",
    TELEGRAM_OWNER_CHAT_ID: "",
    TELEGRAM_OWNER_USER_ID: "",
    TELEGRAM_WEBHOOK_SECRET: "",
    TAVILY_API_KEY: "",
    SMTP_HOST: "",
    SMTP_USER: "",
    SMTP_PASS: "",
    SMTP_SENDER: "",
    REMINDER_EMAIL: "",
    ...extra,
  };
}

function runOrThrow(command: string, args: string[], env: NodeJS.ProcessEnv): void {
  const result = spawnSync(command, args, {
    cwd: BACKEND_DIR,
    env,
    encoding: "utf8",
  });
  if (result.status !== 0) {
    throw new Error(
      `${command} ${args.join(" ")} failed (${result.status})\n${result.stdout}\n${result.stderr}`,
    );
  }
}

async function waitForHealth(baseUrl: string, timeoutMs = 60_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(`${baseUrl}/health`);
      if (response.ok) return;
    } catch {
      // not up yet
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`the backend did not answer ${baseUrl}/health in time`);
}

export async function startBackend(): Promise<RunningBackend> {
  const workDir = fs.mkdtempSync(path.join(os.tmpdir(), "rmx-e2e-"));
  const databasePath = path.join(workDir, "e2e.db");
  const storageDir = path.join(workDir, "file_storage");
  const logFile = path.join(workDir, "backend.log");

  const env = childEnv({
    APP_ENV: "development",
    APP_HOST: "127.0.0.1",
    APP_PORT: String(API_PORT),
    SECRET_KEY: randomBytes(32).toString("hex"),
    DATABASE_URL: `sqlite:///${databasePath.replace(/\\/g, "/")}`,
    FILE_STORAGE_ROOT: storageDir,
    ALLOWED_ORIGINS: WEB_ORIGIN,
    DEV_AUTO_SESSION: "true",
    OLLAMA_WARM_UP_ON_STARTUP: "0",
    PYTHONUNBUFFERED: "1",
  });

  // A real migration run, not create_all: the schema must come from Alembic.
  runOrThrow(PYTHON, ["-m", "alembic", "upgrade", "head"], env);

  // A throwaway owner whose password lives only in this process.
  runOrThrow(
    PYTHON,
    [path.join(BACKEND_DIR, "..", "scripts", "bootstrap_owner.py")],
    {
      ...env,
      OWNER_DISPLAY_NAME: DEMO_OWNER.displayName,
      OWNER_USERNAME: DEMO_OWNER.username,
      OWNER_PASSWORD: randomBytes(18).toString("base64url"),
    },
  );

  const log = fs.openSync(logFile, "w");
  const server: ChildProcess = spawn(
    PYTHON,
    [
      "-m",
      "uvicorn",
      "app.main:app",
      "--host",
      "127.0.0.1",
      "--port",
      String(API_PORT),
      "--log-level",
      "info",
    ],
    {
      cwd: BACKEND_DIR,
      env,
      stdio: ["ignore", log, log],
    },
  );

  const stop = async (): Promise<void> => {
    await new Promise<void>((resolve) => {
      if (server.exitCode !== null || server.signalCode !== null) {
        resolve();
        return;
      }
      server.once("exit", () => resolve());
      spawnSync("taskkill", ["/PID", String(server.pid), "/T", "/F"], {
        stdio: "ignore",
      });
      setTimeout(resolve, 5000);
    });
    fs.closeSync(log);
  };

  try {
    await waitForHealth(API_ORIGIN);
  } catch (error) {
    await stop();
    throw error;
  }

  return {
    baseUrl: API_ORIGIN,
    workDir,
    databasePath,
    storageDir,
    logFile,
    stop,
  };
}

export function readBackendLog(backend: RunningBackend): string {
  try {
    return fs.readFileSync(backend.logFile, "utf8");
  } catch {
    return "";
  }
}

/**
 * Load the local model and answer one short question with it.
 *
 * Measured on this machine: the first llama3 call after it has been evicted
 * takes about 125 s, which is past the backend's own 120 s model timeout and
 * is correctly answered with 503. Once the model is resident the same call
 * takes about 5 s. Embedding a freshly uploaded file evicts llama3 again, so
 * the question check warms the model with real passage text right before it
 * asks. Nothing here is faked: it is the same model, the same prompt shape.
 */
export async function warmModel(prompt: string, timeoutMs = 300_000): Promise<boolean> {
  try {
    const response = await fetch("http://127.0.0.1:11434/api/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        model: "llama3",
        prompt: `${prompt}\nQuestion: How much is the bill and when is it due?`,
        stream: false,
        options: { num_predict: 60 },
      }),
      signal: AbortSignal.timeout(timeoutMs),
    });
    return response.ok;
  } catch {
    return false;
  }
}
