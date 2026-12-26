import { describe, expect, it } from "vitest";
import { parseSse, readSse } from "./sse.js";

const collect = () => {
  const events = [];
  return { events, on: (event, data) => events.push([event, data]) };
};

describe("parseSse", () => {
  it("handles CRLF line endings and comment pings", () => {
    const { events, on } = collect();
    parseSse(on)(': ping - 2026\r\n\r\nevent: session\r\ndata: {"session_id":"a"}\r\n\r\n');
    expect(events).toEqual([["session", { session_id: "a" }]]);
  });

  it("joins an event split at every possible point", () => {
    const text = 'event: message\r\ndata: {"text":"hi"}\r\n\r\nevent: done\ndata: {}\n\n';
    for (let cut = 0; cut <= text.length; cut++) {
      const { events, on } = collect();
      const feed = parseSse(on);
      feed(text.slice(0, cut));
      feed(text.slice(cut));
      expect(events).toEqual([["message", { text: "hi" }], ["done", {}]]);
    }
  });

  it("keeps a multi-byte character split across chunks", async () => {
    const bytes = new TextEncoder().encode('event: message\ndata: {"text":"₹300"}\n\n');
    const stream = new ReadableStream({
      start(controller) {
        for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
        controller.close();
      },
    });
    const { events, on } = collect();
    await readSse(stream, on);
    expect(events).toEqual([["message", { text: "₹300" }]]);
  });
});
