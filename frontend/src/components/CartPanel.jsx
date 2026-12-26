import { secondary } from "../ui.js";
import CartCard from "./CartCard.jsx";
import OrderStepper from "./OrderStepper.jsx";
import PreviewCard from "./PreviewCard.jsx";

export default function CartPanel({ cart, cartError, preview, streaming, refreshKey, onClear, onConfirm, onStartGroup }) {
  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-y-auto p-4">
      {preview?.approvable && <PreviewCard preview={preview} onConfirm={onConfirm} />}
      <CartCard cart={cart} error={cartError} busy={streaming} onClear={onClear} />
      {cart?.restaurant_id && (
        <button type="button" className={secondary} onClick={() => onStartGroup(cart.restaurant_id)}>
          Start a group order with friends
        </button>
      )}
      <OrderStepper refreshKey={refreshKey} />
    </div>
  );
}
