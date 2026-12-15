import { warmModel } from "./support/backend.ts";
import { expect, expectEqual, type Check } from "./support/checks.ts";

type ApiDocument = {
  id: number;
  display_name: string;
  status: string;
  chunk_count: number;
  page_count: number | null;
  has_ocr: boolean | null;
};

function rowFor(page: import("playwright-core").Page, name: string) {
  return page
    .locator("li")
    .filter({ has: page.getByRole("button", { name, exact: true }) })
    .first();
}

/**
 * Stage C: the Documents screen against a real backend and the real local
 * model. Files, owners and the database are throwaway.
 */
export const documentsChecks: Check[] = [
  {
    name: "an uploaded text file becomes ready and is in the API",
    async run({ page, request, apiBaseUrl, webBaseUrl, fixtures }) {
      await page.goto(`${webBaseUrl}/documents`, { waitUntil: "networkidle" });

      await page.locator('input[type="file"]').setInputFiles(fixtures.bill);

      const row = rowFor(page, "electricity-bill.txt");
      await row.waitFor({ state: "visible", timeout: 60_000 });
      await row.getByText("Ready", { exact: true }).waitFor({ timeout: 180_000 });

      const response = await request.get(`${apiBaseUrl}/api/v1/documents`);
      expect(response.ok(), `the document list answered ${response.status()}`);
      const listed = (await response.json()) as ApiDocument[];
      const stored = listed.find((entry) => entry.display_name === "electricity-bill.txt");
      expect(stored, "the uploaded document must be in the API");
      expectEqual(stored.status, "ready", "the stored status");
      expect(stored.chunk_count > 0, "the text must be split into chunks");
    },
  },
  {
    name: "a question gives an answer, a verification line and a citation that opens the page",
    async run({ page, webBaseUrl, fixtures }) {
      await page.goto(`${webBaseUrl}/documents`, { waitUntil: "networkidle" });

      // Embedding the upload evicted the model; load it again before asking.
      const warm = await warmModel(fixtures.billText);
      if (!warm) throw new Error("the local model could not be loaded, so no answer can be tried");

      await page
        .locator("#ask-input")
        .fill("How much is the electricity bill for November and when is it due?");
      await page.getByRole("button", { name: "Ask", exact: true }).click();

      const verified = page.getByText("Checked against your documents", { exact: true });
      const unverified = page.getByText("Couldn't verify this answer", { exact: true });
      try {
        await verified
          .or(unverified)
          .first()
          .waitFor({ state: "visible", timeout: 180_000 });
      } catch (error) {
        const panel = await page
          .locator('section[aria-labelledby="ask-title"]')
          .innerText()
          .catch(() => "(the panel could not be read)");
        throw new Error(
          `${error instanceof Error ? error.message : String(error)}\n--- ask panel ---\n${panel}`,
        );
      }

      await page.getByRole("heading", { name: "Sources" }).waitFor({ timeout: 60_000 });
      const sources = page.getByRole("heading", { name: "Sources" }).locator("..");
      const firstChip = sources.getByRole("button").first();
      const chipText = (await firstChip.innerText()).trim();
      await firstChip.click();

      const viewer = page.getByRole("dialog");
      await viewer.waitFor({ state: "visible" });
      await viewer.getByRole("heading", { level: 2 }).waitFor();
      await viewer.locator("mark").first().waitFor({ state: "visible", timeout: 30_000 });

      const selectedPage = await viewer
        .locator('select[id="viewer-page"]')
        .inputValue()
        .catch(() => "none");
      if (/page (\d+)/i.test(chipText)) {
        const cited = /page (\d+)/i.exec(chipText)?.[1];
        expectEqual(selectedPage, cited, "the viewer must open on the cited page");
      }

      await viewer.getByRole("button", { name: "Close" }).click();
    },
  },
  {
    name: "select two documents, confirm on Cancel first, delete them for good",
    async run({ page, request, apiBaseUrl, webBaseUrl, fixtures }) {
      await page.goto(`${webBaseUrl}/documents`, { waitUntil: "networkidle" });

      await page
        .locator('input[type="file"]')
        .setInputFiles([fixtures.laptop, fixtures.bank]);

      for (const name of ["laptop-invoice.txt", "bank-summary.txt"]) {
        const row = rowFor(page, name);
        await row.waitFor({ state: "visible", timeout: 60_000 });
        await row.getByText("Ready", { exact: true }).waitFor({ timeout: 180_000 });
      }

      const before = (await (
        await request.get(`${apiBaseUrl}/api/v1/documents`)
      ).json()) as ApiDocument[];
      const targets = before.filter((entry) =>
        ["laptop-invoice.txt", "bank-summary.txt"].includes(entry.display_name),
      );
      expectEqual(targets.length, 2, "both documents must exist before deleting");

      await page.getByRole("button", { name: "Select", exact: true }).click();
      await page.getByRole("checkbox", { name: "Select laptop-invoice.txt" }).check();
      await page.getByRole("checkbox", { name: "Select bank-summary.txt" }).check();

      await page.getByRole("button", { name: "Delete 2 documents" }).click();

      const confirm = page.getByRole("dialog");
      await confirm
        .getByText("This permanently deletes the files, their text and their search data.")
        .waitFor();

      const focusedText = await page.evaluate(() => document.activeElement?.textContent?.trim());
      expectEqual(focusedText, "Cancel", "focus must start on Cancel");

      await confirm.getByRole("button", { name: "Delete 2", exact: true }).click();
      await page.getByText("Deleted 2 documents", { exact: true }).waitFor({ timeout: 30_000 });

      for (const target of targets) {
        const response = await request.get(`${apiBaseUrl}/api/v1/documents/${target.id}`);
        expectEqual(response.status(), 404, "the document must be gone from the API");
      }
    },
  },
  {
    name: "slash focuses the ask box and the scope control narrows the search",
    async run({ page, webBaseUrl }) {
      await page.goto(`${webBaseUrl}/documents`, { waitUntil: "networkidle" });
      await page.getByRole("heading", { level: 1, name: "Documents" }).click();

      await page.keyboard.press("/");
      const focusedId = await page.evaluate(() => document.activeElement?.id ?? "");
      expectEqual(focusedId, "ask-input", "the ask box must take focus");

      await page.getByRole("button", { name: "Scope: All documents" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByText("Choose documents").waitFor();
      await dialog.getByRole("checkbox", { name: "electricity-bill.txt" }).check();
      await dialog.getByRole("button", { name: "Done", exact: true }).click();

      await page
        .getByRole("button", { name: "Scope: electricity-bill.txt" })
        .waitFor({ timeout: 10_000 });

      await page.getByRole("button", { name: "Scope: electricity-bill.txt" }).click();
      await page.getByRole("dialog").getByRole("button", { name: "All documents" }).click();
      await page.getByRole("dialog").getByRole("button", { name: "Done", exact: true }).click();
      await page.getByRole("button", { name: "Scope: All documents" }).waitFor();
    },
  },
  {
    name: "a generated scan is read by OCR, marked Scanned, and its answer carries the scan banner",
    async run({ page, request, apiBaseUrl, webBaseUrl, fixtures }) {
      await page.goto(`${webBaseUrl}/documents`, { waitUntil: "networkidle" });

      await page.locator('input[type="file"]').setInputFiles(fixtures.scan);

      const row = rowFor(page, "library-card.png");
      await row.waitFor({ state: "visible", timeout: 60_000 });
      await row.getByText("Ready", { exact: true }).waitFor({ timeout: 180_000 });
      await row.getByText("Scanned", { exact: true }).waitFor({ timeout: 10_000 });

      const listed = (await (
        await request.get(`${apiBaseUrl}/api/v1/documents`)
      ).json()) as ApiDocument[];
      const stored = listed.find((entry) => entry.display_name === "library-card.png");
      expect(stored, "the uploaded scan must be in the API");
      expectEqual(stored.status, "ready", "the stored status of the scan");
      expectEqual(stored.has_ocr, true, "the API must mark the scan as OCR text");
      expect(stored.chunk_count > 0, "OCR text must be split into chunks");

      // Embedding the upload evicted the model; load it again before asking.
      const warm = await warmModel(fixtures.scanText);
      if (!warm) throw new Error("the local model could not be loaded, so no scan answer can be tried");

      await page.getByRole("button", { name: "Scope: All documents" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByText("Choose documents").waitFor();
      await dialog.getByRole("checkbox", { name: "library-card.png" }).check();
      await dialog.getByRole("button", { name: "Done", exact: true }).click();

      await page.locator("#ask-input").fill("What is the library card number?");
      await page.getByRole("button", { name: "Ask", exact: true }).click();

      await page
        .getByText("This came from a scan. Check the original before relying on it.", {
          exact: true,
        })
        .waitFor({ state: "visible", timeout: 180_000 });

      await page.getByText("Checked against your documents", { exact: true }).waitFor({ timeout: 60_000 });
      await page.getByRole("heading", { name: "Sources" }).waitFor({ timeout: 10_000 });
    },
  },
];
