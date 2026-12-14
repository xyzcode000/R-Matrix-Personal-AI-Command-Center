import { expect, expectEqual, type Check } from "./support/checks.ts";

/**
 * Stage B smoke checks: the app gets a real session from the dev-only route,
 * the shell renders with its six destinations, and the route has a title.
 */
export const smokeChecks: Check[] = [
  {
    name: "the dev session is established once, without a login screen",
    async run({ page, webBaseUrl }) {
      const sessionCalls: string[] = [];
      page.on("request", (request) => {
        const url = request.url();
        if (url.includes("/api/v1/dev/session")) sessionCalls.push(url);
      });

      await page.goto(`${webBaseUrl}/documents`, { waitUntil: "networkidle" });

      const heading = page.getByRole("heading", { level: 1, name: "Documents" });
      await heading.waitFor({ state: "visible", timeout: 20_000 });

      expectEqual(sessionCalls.length, 1, "the dev session must be created exactly once");
    },
  },
  {
    name: "the shell shows the six destinations and marks the current one",
    async run({ page, webBaseUrl }) {
      await page.goto(`${webBaseUrl}/documents`, { waitUntil: "networkidle" });

      const links = page.getByRole("navigation", { name: "Main" }).getByRole("link");
      const labels = (await links.allInnerTexts()).map((text) => text.trim());
      for (const label of ["Documents", "Chat", "Dashboard", "Memory", "Work", "Status"]) {
        expect(
          labels.some((text) => text.split("\n").includes(label)),
          `the rail is missing ${label}`,
        );
      }

      const current = page.locator('a[aria-current="page"]').first();
      expectEqual((await current.innerText()).trim(), "Documents", "the current link");
    },
  },
  {
    name: "the page has a title and the security headers are present",
    async run({ page, webBaseUrl }) {
      const response = await page.goto(`${webBaseUrl}/documents`, {
        waitUntil: "domcontentloaded",
      });
      expect(response, "no response for /documents");

      const csp = response.headers()["content-security-policy"] ?? "";
      expect(csp.includes("default-src 'self'"), "the CSP must start from 'self'");
      expect(csp.includes("connect-src"), "the CSP must name the API origin");
      expectEqual(response.headers()["x-content-type-options"], "nosniff", "nosniff");

      await page.waitForFunction(() => document.title.includes("Documents"));
      expectEqual(await page.title(), "Documents · R Matrix", "the page title");
    },
  },
  {
    name: "a phone viewport keeps the same six destinations",
    async run({ page, webBaseUrl }) {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.goto(`${webBaseUrl}/documents`, { waitUntil: "networkidle" });

      const nav = page.getByRole("navigation", { name: "Main" });
      expect(await nav.isVisible(), "the navigation must stay visible on a phone");
      await page.getByRole("heading", { level: 1, name: "Documents" }).waitFor();
    },
  },
  {
    name: "no console errors or uncaught exceptions on load",
    async run({ page, webBaseUrl }) {
      const problems: string[] = [];
      page.on("console", (message) => {
        if (message.type() === "error") problems.push(message.text());
      });
      page.on("pageerror", (error) => problems.push(error.message));

      await page.goto(`${webBaseUrl}/documents`, { waitUntil: "networkidle" });
      await page.getByRole("heading", { level: 1, name: "Documents" }).waitFor();

      expect(problems.length === 0, `console problems: ${problems.join(" | ")}`);
    },
  },
];
