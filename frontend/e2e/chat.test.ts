import type { APIRequestContext } from "playwright-core";

import { warmModel } from "./support/backend.ts";
import { expect, expectEqual, type Check } from "./support/checks.ts";

type ApiConversation = {
  id: number;
  title: string;
  message_count: number;
};

type ApiMessage = {
  id: number;
  role: string;
  content: string;
};

async function listConversations(
  request: APIRequestContext,
  apiBaseUrl: string,
): Promise<ApiConversation[]> {
  const response = await request.get(`${apiBaseUrl}/api/v1/conversations?limit=50&offset=0`);
  expect(response.ok(), `the conversation list answered ${response.status()}`);
  return (await response.json()) as ApiConversation[];
}

/**
 * Stage D: the Chat screen against a real backend and the real local model.
 */
export const chatChecks: Check[] = [
  {
    name: "a new chat streams a reply token by token and saves it",
    async run({ page, request, apiBaseUrl, webBaseUrl }) {
      await page.goto(`${webBaseUrl}/chat`, { waitUntil: "networkidle" });
      await page.getByRole("heading", { level: 1, name: "Chat" }).waitFor();

      const warm = await warmModel("Say OK.");
      if (!warm) throw new Error("the local model could not be loaded, so chat cannot be tried");

      await page.getByRole("button", { name: "New chat", exact: true }).first().click();
      const input = page.getByLabel("Message", { exact: true });
      await input.waitFor({ state: "visible", timeout: 20_000 });

      const prompt = "List four short tips for keeping a desk tidy. One tip per line.";
      await input.fill(prompt);
      await page.getByRole("button", { name: "Send", exact: true }).click();

      await page
        .locator('article[data-role="user"]')
        .getByText(prompt, { exact: true })
        .waitFor({ state: "visible", timeout: 5_000 });

      const streamingBubble = page.locator('article[data-turn-phase="streaming"]');
      await streamingBubble.waitFor({ state: "visible", timeout: 30_000 });

      // Sample the reply as tokens arrive; it must grow across several samples.
      const lengths: number[] = [];
      let lastLength = -1;
      const deadline = Date.now() + 180_000;
      while (Date.now() < deadline) {
        const live = page.locator('article[data-turn-phase="streaming"]');
        if ((await live.count()) === 0) break;
        const text = (await live.first().innerText().catch(() => "")).trim();
        const bodyLength = text.replace(/^Assistant\s*/, "").length;
        if (bodyLength > 0 && bodyLength !== lastLength) {
          lengths.push(bodyLength);
          lastLength = bodyLength;
        }
        await page.waitForTimeout(100);
      }

      expect(
        lengths.length >= 2,
        `the reply text must grow over time; saw lengths ${lengths.join(", ")}`,
      );

      // The saved turn replaces the streamed one with the stored messages.
      await page
        .locator('article[data-turn-phase]')
        .waitFor({ state: "detached", timeout: 30_000 });
      await page.locator('article[data-role="assistant"]').last().waitFor({ state: "visible" });

      const conversations = await listConversations(request, apiBaseUrl);
      expect(conversations.length >= 1, "the new conversation must be in the API");
      const messages = (await (
        await request.get(`${apiBaseUrl}/api/v1/conversations/${conversations[0].id}/messages`)
      ).json()) as ApiMessage[];
      expect(
        messages.some((message) => message.role === "user" && message.content === prompt),
        "the user message must be stored",
      );
      expect(
        messages.some(
          (message) => message.role === "assistant" && message.content.trim().length > 0,
        ),
        "the assistant reply must be stored",
      );
    },
  },
  {
    name: "Stop aborts the reply and Send returns",
    async run({ page, webBaseUrl }) {
      await page.goto(`${webBaseUrl}/chat`, { waitUntil: "networkidle" });
      await warmModel("Say OK.");

      await page.getByRole("button", { name: "New chat", exact: true }).first().click();
      const input = page.getByLabel("Message", { exact: true });
      await input.waitFor({ state: "visible", timeout: 20_000 });

      await input.fill("Write eight long sentences about libraries, computers and books.");
      await page.getByRole("button", { name: "Send", exact: true }).click();

      const stop = page.getByRole("button", { name: "Stop", exact: true });
      await stop.waitFor({ state: "visible", timeout: 30_000 });
      await page.waitForTimeout(2_500);
      expect(await stop.isVisible(), "the reply ended before Stop could be tried");
      await stop.click();

      await page
        .getByRole("button", { name: "Send", exact: true })
        .waitFor({ state: "visible", timeout: 10_000 });

      const stopped = page.locator('article[data-turn-phase="stopped"]');
      await stopped.waitFor({ state: "visible", timeout: 5_000 });
      const before = (await stopped.innerText()).trim();
      await page.waitForTimeout(1_500);
      const after = (await stopped.innerText()).trim();
      expectEqual(after, before, "the reply must stop growing after Stop");
      expect(
        (await page.locator('article[data-turn-phase="streaming"]').count()) === 0,
        "no reply may keep streaming after Stop",
      );
    },
  },
  {
    name: "select two chats, confirm on Cancel first, delete them for good",
    async run({ page, request, apiBaseUrl, webBaseUrl }) {
      await page.goto(`${webBaseUrl}/chat`, { waitUntil: "networkidle" });

      for (let index = 0; index < 2; index += 1) {
        const before = await listConversations(request, apiBaseUrl);
        await page.getByRole("button", { name: "New chat", exact: true }).first().click();
        const deadline = Date.now() + 20_000;
        let created = false;
        while (Date.now() < deadline) {
          const current = await listConversations(request, apiBaseUrl);
          if (current.length === before.length + 1) {
            created = true;
            break;
          }
          await page.waitForTimeout(250);
        }
        expect(created, "New chat must create a conversation in the API");
      }

      await page.reload({ waitUntil: "networkidle" });
      const existing = await listConversations(request, apiBaseUrl);
      expect(existing.length >= 2, "there must be at least two chats to delete");
      const targets = existing.slice(0, 2);

      await page.getByRole("button", { name: "Select", exact: true }).click();
      const checkboxes = page.locator(
        'section[aria-label="Conversations"] input[type="checkbox"][aria-label^="Select "]',
      );
      expect((await checkboxes.count()) >= 2, "both chats must have a checkbox");
      await checkboxes.nth(0).check();
      await checkboxes.nth(1).check();

      await page.getByRole("button", { name: "Delete 2 chats", exact: true }).click();

      const dialog = page.getByRole("dialog");
      await dialog.getByRole("heading", { name: "Delete 2 chats?" }).waitFor();
      await dialog
        .getByText("This permanently deletes the chats and every message in them.")
        .waitFor();
      await dialog
        .getByText("Memories that were saved from these chats are kept.")
        .waitFor();

      const focusedText = await page.evaluate(() => document.activeElement?.textContent?.trim());
      expectEqual(focusedText, "Cancel", "focus must start on Cancel");

      await dialog.getByRole("button", { name: "Delete 2", exact: true }).click();
      await page.getByText("Deleted 2 chats", { exact: true }).waitFor({ timeout: 30_000 });

      for (const target of targets) {
        const response = await request.get(`${apiBaseUrl}/api/v1/conversations/${target.id}`);
        expectEqual(response.status(), 404, "the chat must be gone from the API");
      }
    },
  },
];
