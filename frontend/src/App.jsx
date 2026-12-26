import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { ApiError, api, clearToken, getToken, setToken, setUnauthorizedHandler } from "./api.js";
import { chatReducer, clearChat, loadChat, saveChat } from "./chatReducer.js";
import AuthScreen from "./components/AuthScreen.jsx";
import CartPanel from "./components/CartPanel.jsx";
import ChatPanel from "./components/ChatPanel.jsx";
import ProfileBar from "./components/ProfileBar.jsx";
import { streamChat } from "./sse.js";
import { primary, secondary } from "./ui.js";

const CART_TOOLS = ["add_to_cart", "update_cart_item"];

function Shell({ user, setUser, onSignOut }) {
  const [chat, dispatch] = useReducer(chatReducer, sessionStorage, loadChat);
  const [cart, setCart] = useState(null);
  const [cartError, setCartError] = useState(null);
  const [turns, setTurns] = useState(0);
  const [hasHistory, setHasHistory] = useState(false);
  const [pane, setPane] = useState("chat"); // small screens show one pane
  const sending = useRef(false);
  const cartRequest = useRef(0);

  useEffect(() => saveChat(sessionStorage, chat), [chat]);

  // Only the newest cart request may update the screen.
  const loadCart = useCallback(async (options) => {
    const request = ++cartRequest.current;
    try {
      const next = await api("/api/cart", options);
      if (request !== cartRequest.current) return;
      setCart(next);
      setCartError(null);
    } catch {
      if (request === cartRequest.current) setCartError("Could not update the cart.");
    }
  }, []);

  // Only decides whether to offer "my usual", so a failure is ignored.
  const loadPreferences = useCallback(() => {
    api("/api/orders/preferences").then(
      (next) => setHasHistory(next.order_count > 0),
      () => {},
    );
  }, []);

  useEffect(() => {
    loadCart();
    loadPreferences();
  }, [loadCart, loadPreferences]);

  function onEvent(event, data) {
    dispatch({ type: "event", event, data });
    if (event === "order" || (event === "tool_result" && CART_TOOLS.includes(data.name))) {
      loadCart();
    }
    if (event === "profile_updated") api("/api/auth/me").then(setUser, () => {});
  }

  /** Resolves to false when the server refused the message unread. */
  async function send(message) {
    if (sending.current) return false;
    sending.current = true;
    dispatch({ type: "send", text: message });
    try {
      await streamChat({ message, session_id: chat.sessionId }, onEvent);
      dispatch({ type: "end" }); // no effect after `done`
      return true;
    } catch (failure) {
      if (!(failure instanceof ApiError)) {
        dispatch({ type: "end" });
        return true;
      }
      dispatch({ type: "rejected", error: failure });
      return ![409, 422, 503].includes(failure.status);
    } finally {
      sending.current = false;
      loadCart();
      loadPreferences();
      setTurns((n) => n + 1);
    }
  }

  async function clearCart() {
    dispatch({ type: "invalidate" });
    await loadCart({ method: "DELETE" });
  }

  const tab = (name, label) => (
    <button
      type="button"
      aria-pressed={pane === name}
      onClick={() => setPane(name)}
      className={`flex-1 border-b-2 py-2 text-sm font-semibold ${
        pane === name ? "border-orange-500" : "border-transparent text-slate-500"
      }`}
    >
      {label}
    </button>
  );
  const show = (name) => (pane === name ? "" : "hidden lg:block");

  return (
    <div className="flex h-screen flex-col overflow-hidden">
      <ProfileBar
        user={user}
        busy={chat.streaming}
        onSignOut={onSignOut}
        onSaved={(next) => {
          setUser(next);
          dispatch({ type: "invalidate" });
          loadCart();
        }}
      />
      <nav aria-label="Panels" className="flex bg-white lg:hidden">
        {tab("chat", "Chat")}
        {tab("cart", chat.preview?.approvable ? "Cart · confirm" : "Cart")}
      </nav>
      <main className="grid min-h-0 flex-1 grid-cols-1 grid-rows-1 lg:grid-cols-[3fr_2fr]">
        <section aria-label="Chat" className={`min-h-0 min-w-0 ${show("chat")}`}>
          <ChatPanel
            messages={chat.messages}
            streaming={chat.streaming}
            notice={chat.notice}
            onSend={send}
            hasHistory={hasHistory}
          />
        </section>
        <aside
          aria-label="Cart and order"
          className={`min-h-0 min-w-0 border-slate-200 lg:border-l ${show("cart")}`}
        >
          <CartPanel
            cart={cart}
            cartError={cartError}
            preview={chat.preview}
            streaming={chat.streaming}
            refreshKey={turns}
            onClear={clearCart}
            onConfirm={() => send("yes")}
          />
        </aside>
      </main>
    </div>
  );
}

export default function App() {
  const [token, setCurrentToken] = useState(getToken);
  const [user, setUser] = useState(null);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);

  const signOut = useCallback(() => {
    clearToken();
    clearChat(sessionStorage);
    setCurrentToken(null);
    setUser(null);
  }, []);
  setUnauthorizedHandler(signOut);

  useEffect(() => {
    if (!token) return;
    let stale = false;
    setError(null);
    api("/api/auth/me").then(
      (me) => !stale && setUser(me),
      (failure) => !stale && setError(failure.message),
    );
    return () => {
      stale = true;
    };
  }, [token, attempt]);

  if (!token) {
    return (
      <AuthScreen
        onToken={(next) => {
          clearChat(sessionStorage);
          setToken(next);
          setCurrentToken(next);
        }}
      />
    );
  }
  if (!user) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center gap-3 p-4">
        {error ? (
          <>
            <p role="alert">{error}</p>
            <div className="flex gap-2">
              <button type="button" className={primary} onClick={() => setAttempt((n) => n + 1)}>
                Try again
              </button>
              <button type="button" className={secondary} onClick={signOut}>
                Log out
              </button>
            </div>
          </>
        ) : (
          <p role="status">Loading…</p>
        )}
      </main>
    );
  }
  return <Shell key={token} user={user} setUser={setUser} onSignOut={signOut} />;
}
