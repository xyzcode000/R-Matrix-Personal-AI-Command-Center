/**
 * End-to-end runner.
 *
 * Starts a throwaway backend (temporary database, throwaway owner, dev session
 * on), builds and serves the frontend on 3100, drives the system Edge, then
 * tears everything down. Nothing here touches the real database.
 *
 *   npm run e2e
 */

import fs from "node:fs";

import { openEdge } from "./support/browser.ts";
import { startBackend, type RunningBackend } from "./support/backend.ts";
import { startWeb, type RunningWeb } from "./support/web.ts";
import { createFixtures, removeFixtures, type Fixtures } from "./support/fixtures.ts";
import { smokeChecks } from "./smoke.test.ts";
import { documentsChecks } from "./documents.test.ts";
import { chatChecks } from "./chat.test.ts";
import type { Check } from "./support/checks.ts";

const checks: Check[] = [...smokeChecks, ...documentsChecks, ...chatChecks];

type Result = { name: string; ok: boolean; detail: string };

async function main(): Promise<number> {
  const results: Result[] = [];
  let backend: RunningBackend | null = null;
  let web: RunningWeb | null = null;
  let fixtures: Fixtures | null = null;

  try {
    console.log("starting backend on 8100 …");
    backend = await startBackend();

    fixtures = createFixtures();

    console.log("building and serving the frontend on 3100 …");
    web = await startWeb(backend.baseUrl);

    console.log(`running ${checks.length} checks in the system Edge …`);
    const edge = await openEdge();

    try {
      for (const check of checks) {
        const started = Date.now();
        try {
          await check.run({
            page: edge.page,
            request: edge.context.request,
            fixtures: {
              bill: fixtures.bill,
              laptop: fixtures.laptop,
              bank: fixtures.bank,
              scan: fixtures.scan,
              billText: fixtures.billText,
              scanText: fixtures.scanText,
            },
            webBaseUrl: web.baseUrl,
            apiBaseUrl: backend.baseUrl,
          });
          results.push({ name: check.name, ok: true, detail: `${Date.now() - started} ms` });
          console.log(`PASS  ${check.name}  (${Math.round((Date.now() - started) / 1000)} s)`);
        } catch (error) {
          const detail = error instanceof Error ? error.message : String(error);
          results.push({ name: check.name, ok: false, detail });
          console.log(`FAIL  ${check.name}\n      ${detail}`);
        }
      }
    } finally {
      await edge.close();
    }
  } catch (error) {
    console.error("the harness failed:", error);
    return 2;
  } finally {
    await web?.stop();
    await backend?.stop();
    removeFixtures(fixtures);
    // Screenshots and other run artefacts stay out of the repository.
    fs.rmSync("e2e/.tmp-web.log", { force: true });
  }

  const failed = results.filter((result) => !result.ok);
  console.log(
    `\n${results.length - failed.length} passed, ${failed.length} failed, ${results.length} total`,
  );
  return failed.length === 0 ? 0 : 1;
}

main().then((code) => process.exit(code));
