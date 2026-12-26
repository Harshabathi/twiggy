import { guardrail } from "../guardrails.js";
import { card, rupees, secondary } from "../ui.js";
import GuardrailAlert from "./GuardrailAlert.jsx";

export default function CartCard({ cart, busy, error, onClear }) {
  return (
    <section aria-labelledby="cart-title" className={`${card} p-4`}>
      <h2 id="cart-title" className="font-semibold">
        Cart
      </h2>
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-700">
          {error}
        </p>
      )}
      {!cart?.items.length ? (
        <p className="mt-2 text-sm text-slate-500">
          {cart ? "Your cart is empty." : "Loading your cart…"}
        </p>
      ) : (
        <>
          <p className="text-sm break-words text-slate-500">{cart.restaurant_name}</p>
          <ul className="mt-2 divide-y divide-slate-100">
            {cart.items.map((item) => (
              <li key={item.dish_id} className="flex justify-between gap-3 py-2 text-sm">
                <div className="min-w-0 break-words">
                  <p>
                    {item.quantity} × {item.name}
                  </p>
                  {item.safe ? (
                    <p className="text-xs text-emerald-700">✓ Safe for your profile</p>
                  ) : (
                    <p className="text-xs font-semibold text-red-700">
                      ⛔ {item.violations.map((code) => guardrail(code).label).join(", ")}
                    </p>
                  )}
                </div>
                <span className="shrink-0">{rupees(item.line_total)}</span>
              </li>
            ))}
          </ul>
          <p className="flex justify-between border-t border-slate-200 pt-2 font-semibold">
            <span>Total</span>
            <span>{rupees(cart.total)}</span>
          </p>
          {cart.issues.length > 0 && (
            <div className="mt-2 flex flex-col gap-2">
              {cart.issues.map((code) => (
                <GuardrailAlert key={code} code={code} {...guardrail(code)} />
              ))}
            </div>
          )}
          <button type="button" className={`${secondary} mt-3`} disabled={busy} onClick={onClear}>
            Clear cart
          </button>
        </>
      )}
    </section>
  );
}
