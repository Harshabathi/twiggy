import GuardrailAlert from "./GuardrailAlert.jsx";
import ToolInspector from "./ToolInspector.jsx";

// Replies and tool results are untrusted: React text nodes only, no HTML or links.
export default function MessageBubble({ message, thinking }) {
  if (message.role === "user") {
    return (
      <li className="ml-auto max-w-[85%] rounded-2xl bg-ink px-4 py-2 text-sm break-words whitespace-pre-wrap text-white">
        <span className="sr-only">You: </span>
        {message.text}
      </li>
    );
  }

  const { texts, tools, badges, stats, error, interrupted } = message;
  return (
    <li className="flex max-w-[95%] flex-col gap-2">
      <span className="sr-only">Genie: </span>
      {badges.map(({ key, ...badge }) => (
        <GuardrailAlert key={key} {...badge} />
      ))}
      {texts.map((text, i) => (
        <p
          key={i}
          className="rounded-2xl border border-slate-100 bg-white shadow-sm px-4 py-2 text-sm break-words whitespace-pre-wrap"
        >
          {text}
        </p>
      ))}
      {thinking && (
        <p className="animate-pulse text-sm text-slate-500 motion-reduce:animate-none">
          Genie is thinking…
        </p>
      )}
      {error && <GuardrailAlert severity="red" label={error} />}
      {interrupted && (
        <GuardrailAlert severity="amber" label="The reply was interrupted" detail="Send your message again." />
      )}
      {tools.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {tools.map((tool, i) => (
            <ToolInspector key={i} tool={tool} />
          ))}
        </div>
      )}
      {stats && (
        <p className="text-xs text-slate-500">
          {stats.tool_calls} tool {stats.tool_calls === 1 ? "call" : "calls"} ·{(stats.latency_ms / 1000).toFixed(1)} s ·{" "}
          {stats.input_tokens} in / {stats.output_tokens} out tokens · cost{" "}
          {stats.cost_usd === null ? "not set" : `$${stats.cost_usd}`}
        </p>
      )}
    </li>
  );
}
