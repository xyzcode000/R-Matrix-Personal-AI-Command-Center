import { chromium, type Browser, type BrowserContext, type Page } from "playwright-core";

/** The system Edge, so no browser download is needed on this machine. */
export const EDGE_CHANNEL = "msedge";

export type TestBrowser = {
  browser: Browser;
  context: BrowserContext;
  page: Page;
  close: () => Promise<void>;
};

export async function openEdge(viewport = { width: 1280, height: 800 }): Promise<TestBrowser> {
  const browser = await chromium.launch({
    channel: EDGE_CHANNEL,
    headless: true,
  });
  const context = await browser.newContext({
    viewport,
    locale: "en-IN",
    timezoneId: "Asia/Kolkata",
  });
  const page = await context.newPage();
  return {
    browser,
    context,
    page,
    close: async () => {
      await context.close();
      await browser.close();
    },
  };
}
