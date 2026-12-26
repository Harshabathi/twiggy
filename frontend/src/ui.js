export const card = "rounded-2xl border border-slate-100 bg-white shadow-md shadow-slate-200/60";
const button =
  "rounded-xl px-4 py-2 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50";
export const primary = `${button} bg-orange-500 text-white enabled:hover:bg-orange-600`;
export const secondary = `${button} border border-slate-200 bg-white text-slate-700 enabled:hover:bg-slate-50`;
export const field =
  "w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-ink focus:border-orange-500 disabled:bg-slate-100";
export const rupees = (amount) => `₹${amount.toLocaleString("en-IN")}`;
