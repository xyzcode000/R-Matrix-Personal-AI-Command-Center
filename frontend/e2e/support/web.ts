import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

import { API_ORIGIN, FRONTEND_DIR, WEB_ORIGIN, WEB_PORT } from "./config.ts";

export type RunningWeb = {
  baseUrl: string;
  logFile: string;
  stop: () => Promise<void>;
};

async function waitForPage(baseUrl: string, timeoutMs = 60_000): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(baseUrl);
      if (response.ok) return;
    } catch {
      // not up yet
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`the web app did not answer ${baseUrl} in time`);
}

/** Build the app the way a user would, then serve the build on port 3100. */
export async function startWeb(backendBaseUrl = API_ORIGIN): Promise<RunningWeb> {
  const env = {
    ...process.env,
    NEXT_PUBLIC_API_BASE: backendBaseUrl,
    NEXT_PUBLIC_DEV_AUTO_SESSION: "1",
    NODE_ENV: "production",
  };

  const build = spawnSync("npm", ["run", "build"], {
    cwd: FRONTEND_DIR,
    env,
    encoding: "utf8",
    shell: true,
  });
  if (build.status !== 0) {
    throw new Error(`next build failed:\n${build.stdout}\n${build.stderr}`);
  }

  const logFile = path.join(FRONTEND_DIR, "e2e", ".tmp-web.log");
  fs.mkdirSync(path.dirname(logFile), { recursive: true });
  const log = fs.openSync(logFile, "w");
  const server: ChildProcess = spawn(
    "npx",
    ["next", "start", "--port", String(WEB_PORT)],
    {
      cwd: FRONTEND_DIR,
      env: { ...env, NODE_ENV: "production" },
      stdio: ["ignore", log, log],
      shell: true,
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
    await waitForPage(WEB_ORIGIN);
  } catch (error) {
    await stop();
    throw error;
  }

  return { baseUrl: WEB_ORIGIN, logFile, stop };
}
