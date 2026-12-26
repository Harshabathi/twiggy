import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { ApiError, api, clearToken, getToken, setToken, setUnauthorizedHandler } from "./api.js";
import { chatReducer, clearChat, loadChat, saveChat } from "./chatReducer.js";
import AuthScreen from "./components/AuthScreen.jsx";
import CartPanel from "./components/CartPanel.jsx";
import ChatPanel from "./components/ChatPanel.jsx";
import GroupOrderPage from "./components/GroupOrderPage.jsx";
import ProfileBar from "./components/ProfileBar.jsx";
import { captureCode, clearCode, getCode, getGroupId, setGroupId } from "./group.js";
import { streamChat } from "./sse.js";
import { primary, secondary } from "./ui.js";

const CART_TOOLS = ["add_to_cart", "update_cart_item"];

function Shell({ user, setUser, onSignOut, group }) {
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

  async function startGroup(restaurantId) {
    try {
      const next = await api("/api/group-orders", {
        method: "POST",
        body: { restaurant_id: restaurantId },
      });
      group.open(next.group_id);
    } catch (failure) {
      setCartError(failure.message);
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
      {group.error && (
        <p role="alert" className="bg-amber-50 px-4 py-2 text-sm text-amber-900">
          Could not join the group order: {group.error}
        </p>
      )}
      {group.id && !group.shown && (
        <button
          type="button"
          className="bg-orange-50 px-4 py-2 text-sm font-semibold text-orange-700"
          onClick={() => group.open(group.id)}
        >
          Return to group order
        </button>
      )}
      {group.shown ? (
        <GroupOrderPage key={group.id} groupId={group.id} user={user} onBack={group.back} />
      ) : (
        <>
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
                onStartGroup={startGroup}
              />
            </aside>
          </main>
        </>
      )}
    </div>
  );
}

export default function App() {
  const [token, setCurrentToken] = useState(getToken);
  const [user, setUser] = useState(null);
  const [error, setError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [code, setCode] = useState(() => {
    captureCode(window.location, window.history, sessionStorage);
    return getCode(sessionStorage);
  });
  const [groupId, setCurrentGroup] = useState(() => getGroupId(sessionStorage));
  const [groupShown, setGroupShown] = useState(() => Boolean(getGroupId(sessionStorage)));
  const [joinError, setJoinError] = useState(null);

  const openGroup = useCallback((id) => {
    setGroupId(sessionStorage, id);
    setCurrentGroup(id);
    setGroupShown(Boolean(id));
    setJoinError(null);
  }, []);

  // A link pasted into an open tab changes the hash without reloading.
  useEffect(() => {
    const onHash = () => {
      if (captureCode(window.location, window.history, sessionStorage)) {
        setCode(getCode(sessionStorage));
      }
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    if (!user || !code) return;
    let stale = false;
    const done = () => {
      clearCode(sessionStorage);
      setCode(null);
    };
    api("/api/group-orders/join", { method: "POST", body: { code } }).then(
      (joined) => {
        if (stale) return;
        openGroup(joined.group_id);
        done();
      },
      (failure) => {
        if (stale) return;
        setJoinError(failure.message);
        done();
      },
    );
    return () => {
      stale = true;
    };
  }, [user, code, openGroup]);

  const signOut = useCallback(() => {
    clearToken();
    clearChat(sessionStorage);
    setCurrentToken(null);
    setUser(null);
    openGroup(null);
  }, [openGroup]);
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
        joining={Boolean(code)}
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
  const group = {
    id: groupId,
    shown: groupShown,
    error: joinError,
    open: openGroup,
    back: () => setGroupShown(false),
  };
  return <Shell key={token} user={user} setUser={setUser} onSignOut={signOut} group={group} />;
}
