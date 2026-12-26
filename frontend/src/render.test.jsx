import { renderToStaticMarkup } from "react-dom/server";
import { expect, it } from "vitest";
import CartCard from "./components/CartCard.jsx";
import { GroupOrderView } from "./components/GroupOrderPage.jsx";
import MessageBubble from "./components/MessageBubble.jsx";
import StarterChips from "./components/StarterChips.jsx";

const EVIL = "<img src=x onerror=alert(1)>";

it("renders restaurant and model text as plain text", () => {
  const cart = {
    restaurant_name: EVIL,
    total: 1,
    issues: [],
    items: [{ dish_id: "D1", name: EVIL, quantity: 1, line_total: 1, safe: true, violations: [] }],
  };
  const message = { role: "assistant", texts: [EVIL], tools: [], badges: [] };
  const html =
    renderToStaticMarkup(<CartCard cart={cart} />) +
    renderToStaticMarkup(<MessageBubble message={message} />);
  expect(html).not.toContain("<img");
  expect(html.match(/&lt;img/g)).toHaveLength(3);
});

it("offers the usual order only once there is history", () => {
  expect(renderToStaticMarkup(<StarterChips />)).not.toContain("Order my usual");
  expect(renderToStaticMarkup(<StarterChips hasHistory />)).toContain("Order my usual");
});

const group = (isHost) => ({
  group_id: 1,
  status: "OPEN",
  restaurant_name: EVIL,
  is_host: isHost,
  code: isHost ? "secret-code" : null,
  my_total: 1,
  total: 1,
  order_status: null,
  items: [
    { item_id: 1, dish_id: "D1", name: EVIL, member_name: EVIL, mine: false, quantity: 1, line_total: 1, safe: true, violations: [] },
  ],
});

it("gives the link and checkout to the host only", () => {
  const view = (isHost) =>
    renderToStaticMarkup(<GroupOrderView group={group(isHost)} origin="http://app.test" actions={{}} />);
  for (const text of ["secret-code", "Review order", "Remove", "Cancel group"]) {
    expect(view(true)).toContain(text);
    expect(view(false)).not.toContain(text);
  }
  expect(view(false)).not.toContain("<img");
});
