/**
 * Save screenshots of the screens that exist, with fictional data only.
 *
 *   npm run e2e:screens
 *
 * The same throwaway backend and build as the end-to-end run are used, so no
 * real document ever appears in a screenshot.
 */

import fs from "node:fs";
import path from "node:path";

import { openEdge } from "./support/browser.ts";
import { startBackend } from "./support/backend.ts";
import { createFixtures, removeFixtures } from "./support/fixtures.ts";
import { FRONTEND_DIR } from "./support/config.ts";
import { startWeb } from "./support/web.ts";

const OUT = path.resolve(FRONTEND_DIR, "..", "docs", "frontend", "screenshots");

async function main(): Promise<number> {
  fs.mkdirSync(OUT, { recursive: true });
  const backend = await startBackend();
  const fixtures = createFixtures();
  let web = null as Awaited<ReturnType<typeof startWeb>> | null;
  let edge = null as Awaited<ReturnType<typeof openEdge>> | null;

  try {
    web = await startWeb(backend.baseUrl);
    edge = await openEdge({ width: 1280, height: 800 });
    const { page } = edge;

    await page.goto(`${web.baseUrl}/documents`, { waitUntil: "networkidle" });
    await page.locator('input[type="file"]').setInputFiles([fixtures.bill, fixtures.laptop]);

    for (const name of ["electricity-bill.txt", "laptop-invoice.txt"]) {
      const row = page
        .locator("li")
        .filter({ has: page.getByRole("button", { name, exact: true }) })
        .first();
      await row.waitFor({ state: "visible", timeout: 60_000 });
      await row.getByText("Ready", { exact: true }).waitFor({ timeout: 180_000 });
    }

    await page.screenshot({ path: path.join(OUT, "documents-1280.png") });

    await page.getByRole("button", { name: "electricity-bill.txt", exact: true }).click();
    const viewer = page.getByRole("dialog");
    await viewer.waitFor({ state: "visible" });
    await viewer.getByText("R Matrix shows the text it read").waitFor({ timeout: 30_000 });
    await page.screenshot({ path: path.join(OUT, "documents-viewer-1280.png") });
    await viewer.getByRole("button", { name: "Close" }).click();

    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(`${web.baseUrl}/documents`, { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Upload", exact: true }).waitFor();
    await page.screenshot({ path: path.join(OUT, "documents-390.png") });

    console.log(`saved 3 screenshots to ${OUT}`);
    return 0;
  } finally {
    await edge?.close();
    await web?.stop();
    await backend.stop();
    removeFixtures(fixtures);
  }
}

main().then((code) => process.exit(code));
