import { guardrail } from "./guardrails.js";

export const initialState = {
  sessionId: null,
  messages: [],
  preview: null, // {data, approvable, again}
  previous: null, // the preview before the running turn, in case it never starts
  turn: {}, // {preview, again, failed} seen in the running turn
  streaming: false,
  notice: null,
};

const STORAGE_KEY = "genie_chat";

export function loadChat(storage) {
  try {
    const saved = JSON.parse(storage.getItem(STORAGE_KEY));
    if (!saved) return initialState;
    // Reloaded mid-reply: that preview was never fully delivered.
    return saved.streaming ? chatReducer(saved, { type: "end" }) : saved;
  } catch {
    return initialState;
  }
}

export const saveChat = (storage, state) => storage.setItem(STORAGE_KEY, JSON.stringify(state));
export const clearChat = (storage) => storage.removeItem(STORAGE_KEY);

const blocked = (preview) => preview && { ...preview, approvable: false };

function updateReply(state, change) {
  const reply = state.messages.at(-1);
  if (reply?.role !== "assistant") return state;
  return { ...state, messages: [...state.messages.slice(0, -1), { ...reply, ...change(reply) }] };
}

function addBadges(state, badges) {
  if (!badges.length) return state;
  return updateReply(state, (reply) => {
    const known = new Set(reply.badges.map((b) => b.key));
    return { badges: [...reply.badges, ...badges.filter((b) => !known.has(b.key))] };
  });
}

function alert(code, detail = "") {
  return { key: `${code}:${detail}`, code, detail, ...guardrail(code) };
}

/** Badges come from structured fields only, never from message text. */
function resultBadges({ error_code, result }) {
  const badges = [];
  if (error_code) {
    const detail = String(result?.error ?? "").replace(/^.*?\b[A-Z]+(?:_[A-Z]+)+:\s*/, "");
    badges.push(alert(error_code, detail));
  }
  for (const code of result?.issues ?? []) badges.push(alert(code));
  const hidden = result?.hidden_unsafe_matches ?? 0;
  if (hidden > 0) {
    badges.push({
      key: `hidden:${hidden}`,
      severity: "safe",
      label: `${hidden} unsafe ${hidden === 1 ? "dish" : "dishes"} hidden`,
      detail: "Filtered by your diet and allergens",
    });
  }
  const unsafe = (result?.dishes ?? []).filter((dish) => dish.safe === false);
  if (unsafe.length) {
    const names = unsafe.slice(0, 5).map((dish) => dish.name).join(", ");
    badges.push({
      key: `menu:${result.restaurant_id}`,
      severity: "amber",
      label: `${unsafe.length} unsafe for you on this menu`,
      detail: unsafe.length > 5 ? `${names} and ${unsafe.length - 5} more` : names,
    });
  }
  return badges;
}

function applyEvent(state, event, data) {
  switch (event) {
    case "session":
      return { ...state, sessionId: data.session_id };

    case "profile_updated": {
      const allergens = data.allergens.join(", ") || "none";
      return addBadges(state, [
        {
          key: "profile",
          severity: "safe",
          label: "Safety profile updated",
          detail: `Diet: ${data.diet}. Allergens: ${allergens}`,
        },
      ]);
    }

    case "tool_call":
      return updateReply(state, (reply) => ({
        tools: [...reply.tools, { name: data.name, arguments: data.arguments, pending: true }],
      }));

    case "tool_result": {
      const next = updateReply(state, (reply) => {
        const tools = [...reply.tools];
        const index = tools.findLastIndex((t) => t.pending && t.name === data.name);
        if (index >= 0) tools[index] = { ...tools[index], ...data, pending: false };
        return { tools };
      });
      const again =
        data.name === "place_order" && data.error_code === "HIGH_VALUE_RECONFIRM_REQUIRED";
      return addBadges(again ? { ...next, turn: { ...next.turn, again } } : next, resultBadges(data));
    }

    case "preview": {
      const next = {
        ...state,
        preview: { data, approvable: false, again: false },
        turn: { ...state.turn, preview: true },
      };
      return data.requires_reconfirmation
        ? addBadges(next, [alert("HIGH_VALUE_RECONFIRM_REQUIRED")])
        : next;
    }

    case "order":
      return { ...state, preview: null };

    case "message":
      return updateReply(state, (reply) => ({ texts: [...reply.texts, data.text] }));

    case "error":
      return {
        ...updateReply(state, () => ({ error: data.message })),
        preview: blocked(state.preview),
        turn: { ...state.turn, failed: true },
      };

    case "done": {
      const { preview, again, failed } = state.turn;
      const approve = !failed && state.preview && (preview || again);
      return {
        ...updateReply(state, () => ({ stats: data })),
        preview: approve
          ? { ...state.preview, approvable: true, again: Boolean(again) }
          : state.preview,
        streaming: false,
      };
    }

    default:
      return state;
  }
}

export function chatReducer(state, action) {
  switch (action.type) {
    case "send":
      return {
        ...state,
        streaming: true,
        notice: null,
        turn: {},
        previous: state.preview,
        preview: blocked(state.preview), // data kept for the high-value total
        messages: [
          ...state.messages,
          { role: "user", text: action.text },
          { role: "assistant", texts: [], tools: [], badges: [] },
        ],
      };

    case "event":
      return applyEvent(state, action.event, action.data);

    // The stream stopped. Without a `done` the reply was cut off.
    case "end":
      if (!state.streaming) return state;
      return {
        ...updateReply(state, (reply) => ({
          interrupted: true,
          tools: reply.tools.map((t) => ({ ...t, pending: false, interrupted: t.pending })),
        })),
        preview: blocked(state.preview),
        streaming: false,
      };

    // The server refused the request with an HTTP error, before any event.
    case "rejected": {
      const { status, code, message } = action.error;
      // 409, 422 and 503 are refused before the server takes the pending preview.
      if ([409, 422, 503].includes(status)) {
        return {
          ...state,
          streaming: false,
          notice: message,
          messages: state.messages.slice(0, -2),
          preview: state.previous,
        };
      }
      const lost = status === 404 && code === "SESSION_NOT_FOUND";
      return {
        ...updateReply(state, () => ({
          error: lost ? "This chat has expired. Please send that again." : message,
        })),
        streaming: false,
        sessionId: lost ? null : state.sessionId,
        preview: lost ? null : blocked(state.preview),
      };
    }

    // Cart cleared or profile saved: the preview on screen no longer holds.
    case "invalidate":
      return { ...state, preview: blocked(state.preview) };

    default:
      return state;
  }
}
