import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { shareLink } from "../group.js";
import { guardrail } from "../guardrails.js";
import { card, field, primary, rupees, secondary } from "../ui.js";
import { useNow } from "../useNow.js";
import GuardrailAlert from "./GuardrailAlert.jsx";
import OrderStepper from "./OrderStepper.jsx";

const ACTIVE = ["OPEN", "LOCKED"];
const STATUS = {
  OPEN: "Open: everyone can add dishes",
  LOCKED: "Locked while the host checks out",
  PLACED: "Order placed",
  CANCELLED: "The host cancelled this group",
  EXPIRED: "This link has expired",
};

/** Display only. The server checks every dish again at preview and at order. */
export function GroupOrderView({ group, menu, preview, again, busy, error, origin, actions }) {
  const now = useNow(Boolean(preview));
  const open = group.status === "OPEN";
  const members = [...new Set(group.items.map((item) => item.member_name))];
  const mine = Object.fromEntries(
    group.items.filter((item) => item.mine).map((item) => [item.dish_id, item.quantity]),
  );
  const left = preview
    ? Math.max(0, Math.round((Date.parse(preview.confirmation_expires_at) - now) / 1000))
    : 0;

  return (
    <>
      <section aria-labelledby="group-title" className={`${card} p-4`}>
        <h2 id="group-title" className="font-semibold break-words">
          Group order · {group.restaurant_name}
        </h2>
        <p role="status" className="text-sm text-slate-500">
          {STATUS[group.status]}
          {group.order_status && ` · ${group.order_status.replaceAll("_", " ").toLowerCase()}`}
        </p>
        {group.code && ACTIVE.includes(group.status) && (
          <div className="mt-2 flex gap-2">
            <input
              readOnly
              aria-label="Link to share"
              className={field}
              value={shareLink(origin, group.code)}
              onFocus={(e) => e.target.select()}
            />
            <button type="button" className={secondary} onClick={actions.copy}>
              Copy link
            </button>
          </div>
        )}
      </section>

      {error && (
        <GuardrailAlert code={error.code} detail={error.message} {...guardrail(error.code)} />
      )}

      <section aria-labelledby="group-items-title" className={`${card} p-4`}>
        <h3 id="group-items-title" className="font-semibold">
          What everyone added
        </h3>
        {!group.items.length && <p className="mt-2 text-sm text-slate-500">Nothing yet.</p>}
        {members.map((name) => (
          <div key={name} className="mt-2">
            <p className="text-sm font-semibold break-words">{name}</p>
            <ul className="divide-y divide-slate-100">
              {group.items
                .filter((item) => item.member_name === name)
                .map((item) => (
                  <li key={item.item_id} className="flex justify-between gap-3 py-1 text-sm">
                    <div className="min-w-0 break-words">
                      <p>
                        {item.quantity} × {item.name}
                      </p>
                      {!item.safe && (
                        <p className="text-xs font-semibold text-red-700">
                          ⛔ {item.violations.map((code) => guardrail(code).label).join(", ")}
                        </p>
                      )}
                    </div>
                    <span className="shrink-0">
                      {rupees(item.line_total)}
                      {group.is_host && open && (
                        <button
                          type="button"
                          className="ml-2 text-xs text-slate-500 underline"
                          disabled={busy}
                          onClick={() => actions.remove(item.item_id)}
                        >
                          Remove
                        </button>
                      )}
                    </span>
                  </li>
                ))}
            </ul>
          </div>
        ))}
        <p className="mt-2 flex justify-between border-t border-slate-200 pt-2 text-sm">
          <span>Your dishes</span>
          <span>{rupees(group.my_total)}</span>
        </p>
        <p className="flex justify-between font-semibold">
          <span>Total</span>
          <span>{rupees(group.total)}</span>
        </p>

        {group.is_host && ACTIVE.includes(group.status) && (
          <>
            {preview && (
              <div className="mt-3 text-sm">
                <p className="break-words">
                  Deliver to: {preview.delivery_address || "your saved location"}
                </p>
                <p>Arrives in about {preview.eta_min} minutes</p>
                <p className="text-xs text-slate-500">
                  {left > 0
                    ? `Preview expires in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}`
                    : "Preview expired. Review the order again."}
                </p>
              </div>
            )}
            <div className="mt-3 flex flex-wrap gap-2">
              {preview && left > 0 ? (
                <button type="button" className={primary} disabled={busy} onClick={actions.place}>
                  {again
                    ? `Confirm ${rupees(preview.total)} again`
                    : `Confirm order · ${rupees(preview.total)}`}
                </button>
              ) : (
                <button
                  type="button"
                  className={primary}
                  disabled={busy || !group.items.length}
                  onClick={actions.preview}
                >
                  Review order
                </button>
              )}
              {group.status === "LOCKED" && (
                <button type="button" className={secondary} disabled={busy} onClick={actions.unlock}>
                  Edit again
                </button>
              )}
              <button type="button" className={secondary} disabled={busy} onClick={actions.cancel}>
                Cancel group
              </button>
            </div>
          </>
        )}
      </section>

      {open && (
        <section aria-labelledby="group-menu-title" className={`${card} p-4`}>
          <h3 id="group-menu-title" className="font-semibold">
            Add your dishes
          </h3>
          {!menu && <p className="mt-2 text-sm text-slate-500">Loading the menu…</p>}
          <ul className="mt-2 divide-y divide-slate-100">
            {menu?.dishes.map((dish) => {
              const quantity = mine[dish.id] ?? 0;
              return (
                <li key={dish.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                  <div className="min-w-0 break-words">
                    <p>
                      {dish.name} · {rupees(dish.price)}
                    </p>
                    {!dish.safe && (
                      <p className="text-xs font-semibold text-red-700">
                        ⛔ {dish.violations.map((code) => guardrail(code).label).join(", ")}
                      </p>
                    )}
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    {quantity > 0 && (
                      <>
                        <button
                          type="button"
                          aria-label={`One less ${dish.name}`}
                          className={secondary}
                          disabled={busy}
                          onClick={() => actions.set(dish.id, quantity - 1)}
                        >
                          −
                        </button>
                        <span>{quantity}</span>
                      </>
                    )}
                    <button
                      type="button"
                      aria-label={`Add ${dish.name}`}
                      className={secondary}
                      disabled={busy || !dish.safe}
                      onClick={() => actions.set(dish.id, quantity + 1)}
                    >
                      +
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </>
  );
}

/** `user` changes when the profile does, so the menu's safety flags are reloaded. */
export default function GroupOrderPage({ groupId, user, onBack }) {
  const [group, setGroup] = useState(null);
  const [menu, setMenu] = useState(null);
  const [preview, setPreview] = useState(null);
  const [again, setAgain] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [offline, setOffline] = useState(false);
  const latest = useRef(0); // only the newest request may update the screen
  const base = `/api/group-orders/${groupId}`;

  const call = useCallback(async (path, options) => {
    const request = ++latest.current;
    const next = await api(path, options);
    if (request === latest.current) {
      setGroup(next);
      setOffline(false);
    }
    return next;
  }, []);

  const refresh = useCallback(() => call(base).catch(() => setOffline(true)), [call, base]);

  useEffect(() => {
    refresh();
  }, [refresh, user]);

  const active = !group || ACTIVE.includes(group.status);
  useEffect(() => {
    if (!active || busy) return;
    const timer = setInterval(refresh, 5000);
    return () => clearInterval(timer);
  }, [refresh, active, busy]);

  const restaurant = group?.restaurant_id;
  useEffect(() => {
    if (!restaurant) return;
    api(`/api/restaurants/${restaurant}/menu`).then(setMenu, () => setOffline(true));
  }, [restaurant, user]);

  // A preview is only good while the group stays locked.
  const status = group?.status;
  useEffect(() => {
    if (status && status !== "LOCKED") {
      setPreview(null);
      setAgain(false);
    }
  }, [status]);

  async function run(work) {
    setBusy(true);
    setError(null);
    try {
      await work();
    } catch (failure) {
      if (failure.code === "HIGH_VALUE_RECONFIRM_REQUIRED") setAgain(true);
      if (failure.code === "INVALID_CONFIRMATION_ID") setPreview(null);
      setError(failure);
      await refresh();
    } finally {
      setBusy(false);
    }
  }

  const actions = {
    copy: () => navigator.clipboard?.writeText(shareLink(window.location.origin, group.code)),
    set: (dishId, quantity) =>
      run(() => call(`${base}/items/${dishId}`, { method: "PUT", body: { quantity } })),
    remove: (itemId) => run(() => call(`${base}/items/${itemId}`, { method: "DELETE" })),
    preview: () =>
      run(async () => {
        setPreview(await call(`${base}/preview`, { method: "POST" }));
        setAgain(false);
      }),
    unlock: () => run(() => call(`${base}/unlock`, { method: "POST" })),
    cancel: () => run(() => call(`${base}/cancel`, { method: "POST" })),
    place: () =>
      run(async () => {
        await api(`${base}/place`, {
          method: "POST",
          body: { confirmation_id: preview.confirmation_id, high_value_confirmed: again },
        });
        await refresh();
      }),
  };

  return (
    <main className="min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto flex max-w-2xl flex-col gap-3 p-4">
        <button type="button" className={`${secondary} self-start`} onClick={onBack}>
          ← Back to Genie
        </button>
        {offline && (
          <p role="alert" className="text-sm text-red-700">
            Could not update the group order.
          </p>
        )}
        {group ? (
          <GroupOrderView
            group={group}
            menu={menu}
            preview={preview}
            again={again}
            busy={busy}
            error={error}
            origin={window.location.origin}
            actions={actions}
          />
        ) : (
          !offline && <p role="status">Loading…</p>
        )}
        {group?.is_host && group.status === "PLACED" && <OrderStepper refreshKey={group.status} />}
      </div>
    </main>
  );
}
