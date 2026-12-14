import type { Page } from "playwright-core";

export type CheckContext = {
  page: Page;
  webBaseUrl: string;
  apiBaseUrl: string;
};

export type Check = {
  name: string;
  run: (context: CheckContext) => Promise<void>;
};

export function expect(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

export function expectEqual<T>(actual: T, expected: T, message: string): void {
  if (actual !== expected) {
    throw new Error(`${message} (expected ${String(expected)}, got ${String(actual)})`);
  }
}
