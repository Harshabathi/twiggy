import { describe, expect, it } from "vitest";
import { chatReducer, initialState, loadChat } from "./chatReducer.js";

const send = (state, text) => chatReducer(state, { type: "send", text });
const feed = (state, ...events) =>
  events.reduce((s, [event, data]) => chatReducer(s, { type: "event", event, data }), state);
const reply = (state) => state.messages.at(-1);
const reject = (state, status, code = "X") =>
  chatReducer(state, { type: "rejected", error: { status, code, message: "nope" } });

const PREVIEW = ["preview", { total: 2045, items: [], requires_reconfirmation: true }];
const DONE = ["done", { tool_calls: 1 }];
const HIGH_VALUE = [
  "tool_result",
  { name: "place_order", ok: false, error_code: "HIGH_VALUE_RECONFIRM_REQUIRED", result: {} },
];
const previewed = () => feed(send(initialState, "order"), PREVIEW, DONE);

describe("chat reducer", () => {
  it("keeps both messages of one turn", () => {
    const state = feed(send(initialState, "add"), ["message", { text: "a" }], ["message", { text: "b" }]);
    expect(reply(state).texts).toEqual(["a", "b"]);
  });

  it("marks a failed tool result and raises its badge", () => {
    const error = "Error executing tool add_to_cart: ALLERGEN_VIOLATION: Dish D0010 contains one of your allergens";
    const state = feed(
      send(initialState, "add"),
      ["tool_call", { name: "add_to_cart", arguments: { dish_id: "D0010" } }],
      ["tool_result", { name: "add_to_cart", ok: false, error_code: "ALLERGEN_VIOLATION", result: { error } }],
    );
    expect(reply(state).tools[0]).toMatchObject({ pending: false, ok: false });
    expect(reply(state).badges[0]).toMatchObject({
      code: "ALLERGEN_VIOLATION",
      severity: "red",
      detail: "Dish D0010 contains one of your allergens",
    });
  });

  it("flags hidden and unsafe dishes, and no more than the data says", () => {
    const result = { restaurant_id: "R001", dishes: [{ name: "A", safe: false }, { name: "B", safe: true }] };
    const state = feed(
      send(initialState, "menu"),
      ["tool_result", { name: "search_restaurants", ok: true, result: { hidden_unsafe_matches: 2 } }],
      ["tool_result", { name: "get_menu", ok: true, result }],
      ["message", { text: "ALLERGEN_VIOLATION" }],
    );
    expect(reply(state).badges.map((b) => [b.severity, b.label])).toEqual([
      ["safe", "2 unsafe dishes hidden"],
      ["amber", "1 unsafe for you on this menu"],
    ]);
  });

  it("allows Confirm only after done", () => {
    const state = feed(send(initialState, "order"), PREVIEW);
    expect(state.preview.approvable).toBe(false);
    expect(feed(state, DONE).preview).toMatchObject({ approvable: true, again: false });
  });

  it("asks twice for a high value order", () => {
    let state = send(previewed(), "yes");
    expect(state.preview.approvable).toBe(false);
    state = feed(state, HIGH_VALUE, DONE);
    expect(state.preview).toMatchObject({ approvable: true, again: true });
    state = feed(send(state, "yes"), ["order", { order_id: 1 }], DONE);
    expect(state.preview).toBeNull();
  });

  it("drops Confirm after any other message, an error or a cleared cart", () => {
    expect(feed(send(previewed(), "wait"), DONE).preview.approvable).toBe(false);
    const failed = feed(send(initialState, "order"), PREVIEW, ["error", { message: "x" }], DONE);
    expect(failed.preview.approvable).toBe(false);
    expect(chatReducer(previewed(), { type: "invalidate" }).preview.approvable).toBe(false);
  });

  it("marks a stream with no done as interrupted", () => {
    const state = chatReducer(feed(send(initialState, "order"), PREVIEW), { type: "end" });
    expect(reply(state).interrupted).toBe(true);
    expect(state.preview.approvable).toBe(false);
    expect(state.streaming).toBe(false);
  });

  it("restores the preview when the server refuses the message unread", () => {
    for (const status of [409, 503]) {
      const state = reject(send(previewed(), "yes"), status);
      expect(state.preview.approvable).toBe(true);
      expect(state.messages).toHaveLength(2);
      expect(state.notice).toBe("nope");
    }
    expect(reject(send(previewed(), "yes"), 500).preview.approvable).toBe(false);
  });

  it("forgets a lost session", () => {
    const state = feed(send(initialState, "hi"), ["session", { session_id: "s" }], DONE);
    const lost = reject(send(state, "again"), 404, "SESSION_NOT_FOUND");
    expect([lost.sessionId, lost.preview]).toEqual([null, null]);
  });

  it("restores a mid-reply reload as interrupted", () => {
    const saved = JSON.stringify(feed(send(initialState, "order"), PREVIEW));
    const state = loadChat({ getItem: () => saved });
    expect(state.streaming).toBe(false);
    expect(state.preview.approvable).toBe(false);
  });
});
