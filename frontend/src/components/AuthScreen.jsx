import { useState } from "react";
import { api } from "../api.js";
import { field, primary } from "../ui.js";
import { DEFAULT_PROFILE, ProfileFields, toProfile } from "./ProfileEditor.jsx";

const FEATURES = [
  ["Allergen Guard", "Dishes with your allergens are blocked by server code, not just the prompt."],
  ["Preview-First Checkout", "You see items, total and ETA, and nothing is ordered until you say yes."],
  ["MCP Powered", "The same ordering tools work from Genie and other MCP assistants."],
];

const DEMO = { diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 500 };

/** `joining`: opened from a group link, so a new friend states diet and allergens first. */
export default function AuthScreen({ onToken, joining = false }) {
  const [mode, setMode] = useState(joining ? "signup" : "login");
  const [account, setAccount] = useState({ email: "", password: "", name: "" });
  const [profile, setProfile] = useState(DEFAULT_PROFILE);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(joining);
  const signup = mode === "signup";
  const set = (key) => (e) => setAccount({ ...account, [key]: e.target.value });

  async function authenticate(path, body) {
    setBusy(true);
    setError(null);
    try {
      const { token } = await api(path, { method: "POST", body });
      onToken(token);
    } catch (failure) {
      setError(failure.message);
      setBusy(false);
    }
  }

  function submit(e) {
    e.preventDefault();
    const { email, password, name } = account;
    authenticate(
      `/api/auth/${mode}`,
      signup
        ? { email, password, name: name || null, profile: toProfile(profile) }
        : { email, password },
    );
  }

  return (
    <main className="flex min-h-screen flex-col bg-orange-500 px-4 py-4 sm:px-8">
      <header className="mx-auto flex w-full max-w-5xl items-center justify-between gap-3">
        <p className="text-xl font-extrabold text-white">Twiggy Genie</p>
        <button
          type="button"
          aria-expanded={open}
          aria-controls="auth-panel"
          onClick={() => setOpen(!open)}
          className="rounded-xl bg-ink px-5 py-2 text-sm font-bold text-white hover:bg-slate-800"
        >
          Sign in
        </button>
      </header>

      <div className="mx-auto flex w-full max-w-5xl flex-1 flex-col items-center justify-center gap-8 py-10">
        <h1 className="max-w-3xl text-center text-4xl font-extrabold leading-tight tracking-tight !text-white sm:text-5xl">
          Order safely. Just by asking. Twiggy Genie it!
        </h1>
        {joining ? (
          <p role="status" className="max-w-md rounded-2xl bg-white px-5 py-3 text-center text-sm font-semibold text-ink">
            Sign up or log in to join the group order. Your dishes are checked against your own diet
            and allergies.
          </p>
        ) : (
          <button
            type="button"
            disabled={busy}
            onClick={() => authenticate("/api/eval/token", DEMO)}
            className="rounded-full bg-white px-8 py-4 text-center text-base font-extrabold text-ink shadow-lg focus-visible:!outline-white enabled:hover:bg-orange-50 disabled:opacity-60"
          >
            Try demo account (Veg · No peanut · Bengaluru · ₹500)
          </button>
        )}
        {error && !open && (
          <p role="alert" className="rounded-xl bg-white px-4 py-2 text-sm text-red-700">
            {error}
          </p>
        )}

        {open && (
          <div id="auth-panel" className="w-full max-w-md rounded-3xl bg-white p-6 shadow-xl">
            <h2 className="mb-3 text-xl font-extrabold">{signup ? "Create your account" : "Sign in"}</h2>
            <form onSubmit={submit} className="flex flex-col gap-3">
              <label className="text-sm font-medium">
                Email
                <input type="email" required autoFocus autoComplete="email" className={field} value={account.email} onChange={set("email")} />
              </label>
              <label className="text-sm font-medium">
                Password
                <input
                  type="password"
                  required
                  minLength={signup ? 8 : undefined}
                  autoComplete={signup ? "new-password" : "current-password"}
                  className={field}
                  value={account.password}
                  onChange={set("password")}
                />
              </label>
              {signup && (
                <>
                  <label className="text-sm font-medium">
                    Name (optional)
                    <input maxLength={120} autoComplete="name" className={field} value={account.name} onChange={set("name")} />
                  </label>
                  <ProfileFields value={profile} onChange={setProfile} />
                </>
              )}
              {error && (
                <p role="alert" className="text-sm text-red-700">
                  {error}
                </p>
              )}
              <button type="submit" className={primary} disabled={busy}>
                {signup ? "Sign up" : "Log in"}
              </button>
            </form>

            <button
              type="button"
              className="mt-3 text-sm text-slate-600 underline"
              onClick={() => {
                setMode(signup ? "login" : "signup");
                setError(null);
              }}
            >
              {signup ? "I already have an account" : "Create an account"}
            </button>
          </div>
        )}

        <ul className="grid w-full gap-4 md:grid-cols-3">
          {FEATURES.map(([title, text]) => (
            <li key={title} className="flex flex-col rounded-3xl bg-white p-5 shadow-lg">
              <h2 className="text-lg font-extrabold">{title}</h2>
              <p className="mt-1 flex-1 text-sm text-slate-600">{text}</p>
              <span
                aria-hidden="true"
                className="mt-4 flex size-9 items-center justify-center rounded-full bg-orange-500 text-lg font-bold text-white"
              >
                →
              </span>
            </li>
          ))}
        </ul>
      </div>
    </main>
  );
}
