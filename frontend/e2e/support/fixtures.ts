import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { PYTHON } from "./config.ts";

const here = path.dirname(fileURLToPath(import.meta.url));

export type Fixtures = {
  dir: string;
  bill: string;
  laptop: string;
  bank: string;
  scan: string;
  billText: string;
  scanText: string;
};

/** Fictional documents, written to a temporary directory for the uploads. */
export function createFixtures(): Fixtures {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "rmx-fixtures-"));
  const bill = path.join(dir, "electricity-bill.txt");
  const laptop = path.join(dir, "laptop-invoice.txt");
  const bank = path.join(dir, "bank-summary.txt");
  const scan = path.join(dir, "library-card.png");

  const billText = [
    "Krishna Power Board",
    "Electricity bill, November 2026",
    "Account H-2291, Sector 4, Bhilai",
    "Units used: 412",
    "Total due: 4,250 rupees",
    "Due date: 5 December 2026",
    "Pay before the due date to avoid a late fee of 100 rupees.",
    "",
  ].join("\n");
  fs.writeFileSync(bill, billText, "utf8");

  fs.writeFileSync(
    laptop,
    [
      "Invoice 7781",
      "Laptop charger, 65 watt, bought on 12 October 2026",
      "Amount paid: 2,199 rupees",
      "Warranty: 12 months from the date of purchase.",
      "",
    ].join("\n"),
    "utf8",
  );

  fs.writeFileSync(
    bank,
    [
      "Savings account summary",
      "Closing balance on 30 November 2026: 58,140 rupees",
      "Two withdrawals and one deposit were recorded in November.",
      "",
    ].join("\n"),
    "utf8",
  );

  // A real image with printed text, so the backend OCR path is exercised.
  const scanText = [
    "Mountain View Library",
    "Library card number: 4471 2290",
    "Valid until 31 December 2027",
  ].join("\n");
  const made = spawnSync(PYTHON, [path.join(here, "make_scan.py"), scan], {
    encoding: "utf8",
  });
  if (made.status !== 0) {
    throw new Error(`could not generate the scan fixture:\n${made.stdout}\n${made.stderr}`);
  }

  return { dir, bill, laptop, bank, scan, billText, scanText };
}

export function removeFixtures(fixtures: Fixtures | null): void {
  if (!fixtures) return;
  fs.rmSync(fixtures.dir, { recursive: true, force: true });
}
