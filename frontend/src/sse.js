import { request } from "./api.js";

/** Returns a function to feed decoded text into. Events may be split anywhere. */
export function parseSse(onEvent) {
  let buffer = "";
  let event = "message";
  let data = [];

  return (text) => {
    const lines = (buffer + text).split("\n");
    buffer = lines.pop();
    for (let line of lines) {
      if (line.endsWith("\r")) line = line.slice(0, -1);
      if (line === "") {
        if (data.length) onEvent(event, JSON.parse(data.join("\n")));
        event = "message";
        data = [];
        continue;
      }
      if (line.startsWith(":")) continue; // comment ping
      const colon = line.indexOf(":");
      const field = colon < 0 ? line : line.slice(0, colon);
      const value = colon < 0 ? "" : line.slice(colon + 1).replace(/^ /, "");
      if (field === "event") event = value;
      else if (field === "data") data.push(value);
    }
  };
}

export async function readSse(stream, onEvent) {
  const feed = parseSse(onEvent);
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    feed(decoder.decode(value, { stream: true }));
  }
}

/** POST /api/chat. EventSource cannot POST or send headers, hence fetch. */
export async function streamChat(body, onEvent) {
  const response = await request("/api/chat", { method: "POST", body });
  await readSse(response.body, onEvent);
}
