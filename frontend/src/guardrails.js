const LABELS = {
  ALLERGEN_VIOLATION: "Allergen blocked",
  DIET_VIOLATION: "Diet rule blocked",
  HIGH_VALUE_RECONFIRM_REQUIRED: "High-value order: confirm twice",
  RESTAURANT_CLOSED: "Restaurant closed",
  BUDGET_EXCEEDED: "Over your spend limit",
  INVALID_CONFIRMATION_ID: "Preview out of date",
  CROSS_RESTAURANT_CONFLICT: "One restaurant per cart",
  NOT_CANCELLABLE: "Order can no longer be cancelled",
  OUT_OF_DELIVERY_AREA: "Outside delivery area",
  GROUP_NOT_FOUND: "No such group order",
  NOT_GROUP_HOST: "Only the host can do that",
  GROUP_NOT_OPEN: "Group order is closed",
  GROUP_FULL: "Group order is full",
};
const BLOCKED = new Set(["ALLERGEN_VIOLATION", "DIET_VIOLATION"]);

/** Display only: the backend has already decided. Unknown codes show as amber. */
export function guardrail(code) {
  return { label: LABELS[code] ?? "Request refused", severity: BLOCKED.has(code) ? "red" : "amber" };
}
