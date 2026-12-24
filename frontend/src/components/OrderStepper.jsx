import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { guardrail } from "../guardrails.js";
import { card, rupees, secondary } from "../ui.js";
import { useNow } from "../useNow.js";
import GuardrailAlert from "./GuardrailAlert.jsx";

const STEPS = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"];
const label = (status) => status.replaceAll("_", " ").toLowerCase();
const finished = (status) => status === "DELIVERED" || status === "CANCELLED";

/** The latest order. `refreshKey` changes when a chat turn may have changed it. */
export default function OrderStepper({ refreshKey }) {
  const [order, setOrder] = useState(null);
  const [receivedAt, setReceivedAt] = useState(0);
  const [error, setError] = useState(null);
  const [refusal, setRefusal] = useState(null);
  const [cancelling, setCancelling] = useState(false);
  const latest = useRef(0); // only the newest request may update the screen

  const load = useCallback(async (path, options) => {
    const request = ++latest.current;
    try {
      const next = await api(path, options);
      if (request !== latest.current) return;
      setOrder(next);
      setReceivedAt(Date.now());
      setError(null);
    } catch (failure) {
      if (request !== latest.current) return;
      if (failure.code === "ORDER_NOT_FOUND") setOrder(null);
      else throw failure;
    }
  }, []);

  const offline = () => setError("Could not update the order status.");

  useEffect(() => {
    load("/api/orders/latest").catch(offline);
  }, [load, refreshKey]);

  const id = order?.order_id;
  const active = Boolean(order) && !finished(order.status);

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => load(`/api/orders/${id}`).catch(offline), 5000);
    return () => clearInterval(timer);
  }, [load, id, active]);

  useEffect(() => setRefusal(null), [id]);

  const now = useNow(active);

  async function cancel() {
    setCancelling(true);
    setRefusal(null);
    try {
      await load(`/api/orders/${id}/cancel`, { method: "POST" });
    } catch (failure) {
      setRefusal(failure);
      await load(`/api/orders/${id}`).catch(offline);
    } finally {
      setCancelling(false);
    }
  }

  const current = STEPS.indexOf(order?.status);
  const seconds =
    order?.next_status_in_seconds == null
      ? null
      : Math.max(0, Math.round(order.next_status_in_seconds - (now - receivedAt) / 1000));

  return (
    <section aria-labelledby="order-title" className={`${card} p-4`}>
      <h2 id="order-title" className="font-semibold">
        {order ? `Order #${order.order_id}` : "Order status"}
      </h2>
      {error && (
        <p role="alert" className="mt-1 text-sm text-red-700">
          {error}
        </p>
      )}
      {!order ? (
        <p className="mt-2 text-sm text-slate-500">No orders yet.</p>
      ) : (
        <>
          <p className="text-sm break-words text-slate-500">
            {order.restaurant_name} · {rupees(order.total)}
          </p>
          {order.status === "CANCELLED" ? (
            <p className="mt-3 rounded-xl border border-slate-200 bg-slate-100 px-3 py-2 text-sm font-semibold">
              ✕ This order was cancelled
            </p>
          ) : (
            <ol aria-label="Order progress" className="mt-3 flex">
              {STEPS.map((step, i) => {
                const done = i < current || order.status === "DELIVERED";
                const here = i === current && !done;
                return (
                  <li
                    key={step}
                    aria-current={here ? "step" : undefined}
                    className="flex min-w-0 flex-1 flex-col items-center text-center"
                  >
                    <div className="flex w-full items-center">
                      <span className={`h-0.5 flex-1 ${i === 0 ? "invisible" : i <= current ? "bg-emerald-600" : "bg-slate-200"}`} />
                      <span
                        className={`flex size-6 shrink-0 items-center justify-center rounded-full text-xs font-bold ${
                          done
                            ? "bg-emerald-600 text-white"
                            : here
                              ? "bg-orange-500 text-white"
                              : "bg-slate-200 text-slate-600"
                        }`}
                      >
                        {done ? "✓" : i + 1}
                      </span>
                      <span className={`h-0.5 flex-1 ${i === STEPS.length - 1 ? "invisible" : i < current ? "bg-emerald-600" : "bg-slate-200"}`} />
                    </div>
                    <span className="mt-1 text-[10px] leading-tight break-words capitalize">
                      {label(step)}
                    </span>
                  </li>
                );
              })}
            </ol>
          )}
          {order.next_status && seconds !== null && (
            <p className="mt-2 text-xs text-slate-500">
              {seconds > 0 ? `Next: ${label(order.next_status)} in ${seconds} s` : "Updating…"}
            </p>
          )}
          {refusal && (
            <div className="mt-2">
              <GuardrailAlert code={refusal.code} detail={refusal.message} {...guardrail(refusal.code)} />
            </div>
          )}
          {order.cancellable && (
            <button type="button" className={`${secondary} mt-3`} disabled={cancelling} onClick={cancel}>
              {cancelling ? "Cancelling…" : "Cancel order"}
            </button>
          )}
        </>
      )}
    </section>
  );
}
