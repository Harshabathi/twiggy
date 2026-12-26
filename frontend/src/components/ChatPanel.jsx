import { useEffect, useRef, useState } from "react";
import { field, primary } from "../ui.js";
import MessageBubble from "./MessageBubble.jsx";
import StarterChips from "./StarterChips.jsx";

export default function ChatPanel({ messages, streaming, notice, onSend, hasHistory }) {
  const [draft, setDraft] = useState("");
  const scroller = useRef(null);
  const atBottom = useRef(true);

  // Follow new content only if the reader has not scrolled up.
  useEffect(() => {
    const el = scroller.current;
    if (atBottom.current) el.scrollTop = el.scrollHeight;
  }, [messages]);

  async function send(text) {
    const message = text.trim();
    if (!message || streaming) return;
    atBottom.current = true;
    setDraft("");
    const accepted = await onSend(message);
    if (!accepted) setDraft(message); // refused before it was read: keep the text
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div
        ref={scroller}
        onScroll={(e) => {
          const el = e.currentTarget;
          atBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
        }}
        className="min-h-0 flex-1 overflow-y-auto p-4"
      >
        {messages.length === 0 && (
          <p className="text-sm text-slate-500">
            Tell Genie what you feel like eating, or pick a sample below. Nothing is ordered until
            you say yes to a preview.
          </p>
        )}
        <ul role="log" aria-live="polite" aria-label="Conversation" className="flex flex-col gap-4">
          {messages.map((message, i) => (
            <MessageBubble
              key={i}
              message={message}
              thinking={streaming && i === messages.length - 1}
            />
          ))}
        </ul>
      </div>
      <div className="border-t border-slate-200 p-3">
        {notice && (
          <p role="alert" className="mb-2 text-sm text-red-700">
            {notice}
          </p>
        )}
        <StarterChips disabled={streaming} onPick={send} hasHistory={hasHistory} />
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            send(draft);
          }}
        >
          <input
            aria-label="Message Genie"
            className={field}
            placeholder="Something spicy under ₹300…"
            maxLength={1000}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            disabled={streaming}
          />
          <button type="submit" className={primary} disabled={streaming || !draft.trim()}>
            Send
          </button>
        </form>
      </div>
    </div>
  );
}
