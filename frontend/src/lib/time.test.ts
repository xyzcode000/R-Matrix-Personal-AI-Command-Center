import { describe, expect, it } from "vitest";

import {
  describeUntil,
  formatIstDate,
  greetingForIstTime,
  inputValueToApi,
  parseApiTimestamp,
  toIstInputLocal,
  toIstInputValue,
} from "@/lib/time";

describe("parseApiTimestamp", () => {
  it("treats a timestamp with no designator as UTC", () => {
    const date = parseApiTimestamp("2026-12-15T09:00:00");
    expect(date?.toISOString()).toBe("2026-12-15T09:00:00.000Z");
  });

  it("respects an explicit Z", () => {
    const date = parseApiTimestamp("2026-12-15T09:00:00Z");
    expect(date?.toISOString()).toBe("2026-12-15T09:00:00.000Z");
  });

  it("respects an explicit offset", () => {
    const date = parseApiTimestamp("2026-12-15T14:30:00+05:30");
    expect(date?.toISOString()).toBe("2026-12-15T09:00:00.000Z");
  });

  it("accepts a space instead of the T", () => {
    const date = parseApiTimestamp("2026-12-15 09:00:00");
    expect(date?.toISOString()).toBe("2026-12-15T09:00:00.000Z");
  });

  it("returns null for empty or invalid values", () => {
    expect(parseApiTimestamp(null)).toBeNull();
    expect(parseApiTimestamp("")).toBeNull();
    expect(parseApiTimestamp("not a date")).toBeNull();
  });
});

describe("IST display", () => {
  it("shows 09:00 UTC as 14:30 in India", () => {
    expect(toIstInputValue("2026-12-15T09:00:00")).toBe("2026-12-15 14:30");
  });

  it("rolls the date forward when IST is past midnight", () => {
    expect(toIstInputValue("2026-12-15T20:00:00Z")).toBe("2026-12-16 01:30");
  });

  it("formats a date in IST", () => {
    expect(formatIstDate("2026-12-15T20:00:00Z")).toContain("16");
  });

  it("gives a datetime-local value for an input", () => {
    expect(toIstInputLocal("2026-12-15T09:00:00Z")).toBe("2026-12-15T14:30");
  });
});

describe("inputValueToApi", () => {
  it("turns a local input value into the API's IST string", () => {
    expect(inputValueToApi("2026-12-15T09:00")).toBe("2026-12-15 09:00");
  });

  it("returns an empty string for an empty input", () => {
    expect(inputValueToApi("  ")).toBe("");
  });
});

describe("describeUntil", () => {
  const now = new Date("2026-12-15T09:00:00Z");

  it("counts hours ahead", () => {
    expect(describeUntil(new Date("2026-12-15T12:00:00Z"), now)).toBe("in 3 hours");
  });

  it("counts minutes ago", () => {
    expect(describeUntil(new Date("2026-12-15T08:30:00Z"), now)).toBe("30 minutes ago");
  });

  it("counts days", () => {
    expect(describeUntil(new Date("2026-12-17T09:00:00Z"), now)).toBe("in 2 days");
  });
});

describe("greetingForIstTime", () => {
  it("is morning before noon IST", () => {
    expect(greetingForIstTime(new Date("2026-12-15T03:00:00Z"))).toBe("Good morning");
  });

  it("is afternoon in the early afternoon IST", () => {
    expect(greetingForIstTime(new Date("2026-12-15T09:00:00Z"))).toBe("Good afternoon");
  });

  it("is evening after 17:00 IST", () => {
    expect(greetingForIstTime(new Date("2026-12-15T13:00:00Z"))).toBe("Good evening");
  });
});
