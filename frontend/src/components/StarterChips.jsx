const CHIPS = [
  "order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian",
  "I'm hungry",
  "I'm allergic to dairy, show me paneer dishes",
  "Track my order",
];

export default function StarterChips({ disabled, onPick, hasHistory }) {
  const chips = hasHistory ? ["Order my usual", ...CHIPS] : CHIPS;
  return (
    <ul aria-label="Sample requests" className="flex gap-2 overflow-x-auto pb-2">
      {chips.map((chip) => (
        <li key={chip} className="shrink-0">
          <button
            type="button"
            disabled={disabled}
            onClick={() => onPick(chip)}
            title={chip}
            className="max-w-64 truncate rounded-full border border-slate-200 bg-white px-3 py-1 text-xs hover:border-orange-500 disabled:opacity-50"
          >
            {chip}
          </button>
        </li>
      ))}
    </ul>
  );
}
