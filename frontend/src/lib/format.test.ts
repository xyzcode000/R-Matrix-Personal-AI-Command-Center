import { describe, expect, it } from "vitest";

import { formatBytes, formatCount, ordinal } from "@/lib/format";

describe("formatBytes", () => {
  it("shows small values in bytes", () => {
    expect(formatBytes(512)).toBe("512 B");
  });

  it("moves through the units", () => {
    expect(formatBytes(2048)).toBe("2.00 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.00 MB");
    expect(formatBytes(3 * 1024 * 1024 * 1024)).toBe("3.00 GB");
  });

  it("shows a dash for a missing value", () => {
    expect(formatBytes(null)).toBe("—");
  });
});

describe("formatCount", () => {
  it("uses the singular for one", () => {
    expect(formatCount(1, "document")).toBe("1 document");
  });

  it("uses the plural for many", () => {
    expect(formatCount(3, "document")).toBe("3 documents");
  });
});

describe("ordinal", () => {
  it("handles the teens", () => {
    expect(ordinal(11)).toBe("11th");
    expect(ordinal(12)).toBe("12th");
    expect(ordinal(13)).toBe("13th");
  });

  it("handles the rest", () => {
    expect(ordinal(1)).toBe("1st");
    expect(ordinal(2)).toBe("2nd");
    expect(ordinal(3)).toBe("3rd");
    expect(ordinal(21)).toBe("21st");
  });
});
