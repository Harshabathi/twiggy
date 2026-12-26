const CATEGORIES = [
  ["Biryani", "🍛", "Show me biryani", "bg-amber-100"],
  ["North Indian", "🫓", "Show me North Indian food", "bg-orange-100"],
  ["South Indian", "🥘", "Show me South Indian food", "bg-amber-50"],
  ["Dessert", "🍨", "Show me desserts", "bg-orange-50"],
  ["Chinese", "🥡", "Show me Chinese food", "bg-amber-100"],
  ["Cakes", "🍰", "Show me cakes", "bg-orange-100"],
  ["Pizzas", "🍕", "Show me pizzas", "bg-amber-50"],
];

/** Each circle sends a plain chat message; diet and allergen rules stay on the server. */
export default function CategoryRow({ disabled, onPick }) {
  return (
    <section aria-labelledby="mind-title" className="py-4">
      <h2 id="mind-title" className="text-2xl font-extrabold tracking-tight">
        What's on your mind?
      </h2>
      <ul className="mt-4 flex gap-4 overflow-x-auto p-1">
        {CATEGORIES.map(([name, icon, prompt, tint]) => (
          <li key={name} className="shrink-0">
            <button
              type="button"
              disabled={disabled}
              onClick={() => onPick(prompt)}
              className="group flex w-20 flex-col items-center gap-2 rounded-2xl disabled:opacity-50"
            >
              <span
                aria-hidden="true"
                className={`flex size-20 items-center justify-center rounded-full text-4xl transition-transform group-enabled:group-hover:scale-105 motion-reduce:transition-none ${tint}`}
              >
                {icon}
              </span>
              <span className="text-center text-xs font-semibold text-slate-700">{name}</span>
            </button>
          </li>
        ))}
      </ul>
      <p className="mt-3 text-sm text-slate-500">
        Pick a craving or type your own. Nothing is ordered until you say yes to a preview.
      </p>
    </section>
  );
}
