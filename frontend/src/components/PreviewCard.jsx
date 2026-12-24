import { card, primary, rupees } from "../ui.js";
import { useNow } from "../useNow.js";

/** Shown only while a "yes" would approve it. Confirm sends that word through chat. */
export default function PreviewCard({ preview, onConfirm }) {
  const { data, again } = preview;
  const now = useNow(true);
  const left = Math.max(0, Math.round((Date.parse(data.expires_at) - now) / 1000));

  return (
    <section aria-labelledby="preview-title" className={`${card} border-orange-500 p-4`}>
      <h2 id="preview-title" className="font-semibold">
        Order preview
      </h2>
      <p className="text-sm break-words text-slate-500">{data.restaurant_name}</p>
      <ul className="mt-2 text-sm">
        {data.items.map((item) => (
          <li key={item.dish_id} className="flex justify-between gap-3">
            <span className="min-w-0 break-words">
              {item.quantity} × {item.name}
            </span>
            <span className="shrink-0">{rupees(item.line_total)}</span>
          </li>
        ))}
      </ul>
      <p className="mt-2 flex justify-between border-t border-slate-200 pt-2 text-lg font-bold">
        <span>Total</span>
        <span>{rupees(data.total)}</span>
      </p>
      <p className="text-sm break-words">
        Deliver to: {data.delivery_address || "your saved location"}
      </p>
      <p className="text-sm">Arrives in about {data.eta_min} minutes</p>
      <p className="mt-1 text-xs text-slate-500">
        {left > 0
          ? `Preview expires in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`
          : "Preview expired. Confirming will show a new one before anything is ordered."}
      </p>
      <button type="button" className={`${primary} mt-3 w-full`} onClick={onConfirm}>
        {again ? `Confirm ${rupees(data.total)} again` : `Confirm order · ${rupees(data.total)}`}
      </button>
    </section>
  );
}
