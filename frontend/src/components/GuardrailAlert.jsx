const STYLES = {
  red: { box: "border-red-200 bg-red-50 text-red-800", icon: "⛔" },
  amber: { box: "border-amber-300 bg-amber-50 text-amber-900", icon: "⚠" },
  safe: { box: "border-emerald-200 bg-emerald-50 text-emerald-800", icon: "✓" },
};

export default function GuardrailAlert({ severity, label, code, detail }) {
  const style = STYLES[severity];
  return (
    <div
      role={severity === "red" ? "alert" : "status"}
      className={`flex gap-2 rounded-xl border px-3 py-2 text-sm ${style.box}`}
    >
      <span aria-hidden="true">{style.icon}</span>
      <div className="min-w-0 break-words">
        <span className="font-semibold">{label}</span>
        {code && <span className="ml-2 font-mono text-xs">{code}</span>}
        {detail && <p className="text-xs">{detail}</p>}
      </div>
    </div>
  );
}
