import { describe, expect, it } from "vitest";

import { highlightFirstMatch } from "@/lib/text";

describe("highlightFirstMatch", () => {
  it("marks the cited sentence", () => {
    const parts = highlightFirstMatch(
      "Total due: 4,250 rupees by 5 December.",
      "Total due: 4,250 rupees",
    );
    expect(parts).toEqual([
      { text: "", match: false },
      { text: "Total due: 4,250 rupees", match: true },
      { text: " by 5 December.", match: false },
    ].filter((part) => part.text !== ""));
  });

  it("marks a snippet whose line breaks were collapsed by the API", () => {
    const text = "Krishna Power Board\nTotal due: 4,250 rupees\nDue date: 5 December 2026";
    const snippet = "Total due: 4,250 rupees Due date: 5 December 2026";
    const parts = highlightFirstMatch(text, snippet);
    const marked = parts.find((part) => part.match);
    expect(marked?.text).toBe("Total due: 4,250 rupees\nDue date: 5 December 2026");
    expect(marked?.text).not.toContain("Krishna");
  });

  it("ignores case when matching", () => {
    const parts = highlightFirstMatch("INVOICE NUMBER 7781", "invoice number 7781");
    expect(parts.some((part) => part.match)).toBe(true);
  });

  it("falls back to the first phrase of a long excerpt", () => {
    const text = "The meter reading for November is 1042 units.";
    const snippet = `${text} This line continues in another page.`;
    const parts = highlightFirstMatch(text, snippet);
    expect(parts.filter((part) => part.match)).toHaveLength(1);
    expect(parts.find((part) => part.match)?.text).toContain("meter reading");
  });

  it("returns the whole text unmarked when nothing matches", () => {
    const parts = highlightFirstMatch("Short page.", "a completely different sentence");
    expect(parts).toEqual([{ text: "Short page.", match: false }]);
  });

  it("returns the whole text unmarked when there is no snippet", () => {
    expect(highlightFirstMatch("Text", null)).toEqual([{ text: "Text", match: false }]);
  });
});
