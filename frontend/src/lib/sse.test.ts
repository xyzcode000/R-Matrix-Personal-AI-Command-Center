import { describe, expect, it } from "vitest";

import { createSseDecoder } from "@/lib/sse";

describe("createSseDecoder", () => {
  it("reads one data event", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("data: hello\n\n")).toEqual([{ type: "data", data: "hello" }]);
  });

  it("joins several data lines of one event with a newline", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("data: first\ndata: second\n\n")).toEqual([
      { type: "data", data: "first\nsecond" },
    ]);
  });

  it("handles a chunk boundary inside a field name and a blank line", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("da")).toEqual([]);
    expect(decoder.push("ta: par")).toEqual([]);
    expect(decoder.push("t one\n")).toEqual([]);
    expect(decoder.push("\n")).toEqual([{ type: "data", data: "part one" }]);
  });

  it("handles a boundary that splits the blank line itself", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("data: a\n")).toEqual([]);
    expect(decoder.push("\ndata: b\n\n")).toEqual([
      { type: "data", data: "a" },
      { type: "data", data: "b" },
    ]);
  });

  it("recognises [DONE]", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("data: [DONE]\n\n")).toEqual([{ type: "done" }]);
  });

  it("recognises [ERROR: ...] and keeps the message", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("data: [ERROR: the model is busy]\n\n")).toEqual([
      { type: "error", message: "the model is busy" },
    ]);
  });

  it("accepts CRLF line endings", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("data: one\r\n\r\ndata: two\r\n\r\n")).toEqual([
      { type: "data", data: "one" },
      { type: "data", data: "two" },
    ]);
  });

  it("ignores comments and keep-alives", () => {
    const decoder = createSseDecoder();
    expect(decoder.push(": ping\n\ndata: real\n\n")).toEqual([
      { type: "data", data: "real" },
    ]);
  });

  it("ignores the event and id fields", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("event: token\nid: 7\ndata: x\n\n")).toEqual([
      { type: "data", data: "x" },
    ]);
  });

  it("keeps a leading space inside the value, drops only the first", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("data:  two spaces\n\n")).toEqual([
      { type: "data", data: " two spaces" },
    ]);
  });

  it("flushes a last event with no trailing blank line", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("data: last")).toEqual([]);
    expect(decoder.end()).toEqual([{ type: "data", data: "last" }]);
  });

  it("stops after a terminal event", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("data: [DONE]\n\ndata: ignored\n\n")).toEqual([
      { type: "done" },
    ]);
    expect(decoder.push("data: also ignored\n\n")).toEqual([]);
  });

  it("emits nothing for an empty chunk", () => {
    const decoder = createSseDecoder();
    expect(decoder.push("")).toEqual([]);
  });
});
