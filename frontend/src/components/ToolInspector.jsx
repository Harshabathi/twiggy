import { useId, useState } from "react";

function badge(tool) {
  if (tool.pending) return ["Running…", "bg-orange-500 text-white"];
  if (tool.interrupted) return ["Interrupted", "bg-slate-200 text-slate-700"];
  if (tool.ok) return ["✓ OK", "bg-emerald-600 text-white"];
  return [`✕ ${tool.error_code ?? "Error"}`, "bg-red-600 text-white"];
}

export default function ToolInspector({ tool }) {
  const [open, setOpen] = useState(false);
  const panel = useId();
  const [label, style] = badge(tool);

  return (
    <div className={open ? "w-full" : "max-w-full"}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={() => setOpen(!open)}
        className="flex max-w-full flex-wrap items-center gap-2 rounded-full border border-slate-200 bg-white px-3 py-1 text-xs hover:bg-slate-50"
      >
        <span aria-hidden="true">{open ? "▾" : "▸"}</span>
        <span className="font-mono">{tool.name}</span>
        <span className={`rounded-full px-2 font-semibold break-all ${style}`}>{label}</span>
      </button>
      {open && (
        <pre
          id={panel}
          className="mt-1 max-h-64 overflow-auto rounded-xl bg-slate-900 p-3 text-xs text-slate-100"
        >
          {JSON.stringify({ arguments: tool.arguments, result: tool.result }, null, 2)}
        </pre>
      )}
    </div>
  );
}
