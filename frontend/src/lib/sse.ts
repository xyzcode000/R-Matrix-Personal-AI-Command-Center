/**
 * Server-Sent Events decoding for the chat stream.
 *
 * The format is line based, not "split on newline": an event ends at a blank
 * line, an event may carry several `data:` lines that belong together, a chunk
 * from the network may end anywhere (even inside a field name), and lines may
 * end with CRLF or LF. `[DONE]` ends the stream; `[ERROR: <message>]` is a
 * failure the UI must show.
 */

export type SseEvent =
  | { type: "data"; data: string }
  | { type: "done" }
  | { type: "error"; message: string };

const DONE = "[DONE]";
const ERROR_PREFIX = "[ERROR:";
const ERROR_SUFFIX = "]";

/** Convert one complete event block (already split on a blank line). */
function blockToEvent(block: string): SseEvent | null {
  const dataLines: string[] = [];
  for (const line of block.split("\n")) {
    if (line === "" || line.startsWith(":")) continue; // comment / keep-alive
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "data") dataLines.push(value);
    // `event`, `id` and `retry` carry nothing this UI needs.
  }
  if (dataLines.length === 0) return null;
  const data = dataLines.join("\n");

  if (data === DONE) return { type: "done" };
  if (data.startsWith(ERROR_PREFIX) && data.endsWith(ERROR_SUFFIX)) {
    return { type: "error", message: data.slice(ERROR_PREFIX.length, -1).trim() };
  }
  return { type: "data", data };
}

export type SseDecoder = {
  /** Feed one raw text chunk; returns every event it completed. */
  push: (chunk: string) => SseEvent[];
  /** Flush what is left when the stream ends without a trailing blank line. */
  end: () => SseEvent[];
};

export function createSseDecoder(): SseDecoder {
  let buffer = "";
  let finished = false;

  const takeBlocks = (flush: boolean): SseEvent[] => {
    // Normalise CRLF and lone CR so blank-line detection is one rule.
    buffer = buffer.replace(/\r\n?/g, "\n");
    const events: SseEvent[] = [];
    let boundary = buffer.indexOf("\n\n");
    while (boundary !== -1) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = blockToEvent(block);
      if (event) events.push(event);
      boundary = buffer.indexOf("\n\n");
    }
    if (flush && buffer.trim() !== "") {
      const event = blockToEvent(buffer);
      if (event) events.push(event);
      buffer = "";
    }
    return events;
  };

  return {
    push(chunk: string): SseEvent[] {
      if (finished) return [];
      buffer += chunk;
      const events = takeBlocks(false);
      // A terminal event ends the stream: drop anything after it in the same
      // chunk, so a late token can never follow [DONE] or [ERROR: ...].
      const terminal = events.findIndex((event) => event.type !== "data");
      if (terminal !== -1) {
        finished = true;
        buffer = "";
        return events.slice(0, terminal + 1);
      }
      return events;
    },
    end(): SseEvent[] {
      if (finished) return [];
      finished = true;
      return takeBlocks(true);
    },
  };
}

/** Turn a fetch body into a decoded stream of events. */
export async function* readSseStream(
  body: ReadableStream<Uint8Array>,
): AsyncGenerator<SseEvent> {
  const reader = body.getReader();
  const textDecoder = new TextDecoder();
  const decoder = createSseDecoder();
  let finished = false;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) {
        finished = true;
        break;
      }
      for (const event of decoder.push(textDecoder.decode(value, { stream: true }))) {
        yield event;
      }
    }
    for (const event of decoder.end()) yield event;
  } finally {
    // Leaving early (for example after [DONE]) must close the body, not leave
    // the request open on the server.
    if (!finished) await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
