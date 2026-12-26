import { useState } from "react";
import { api } from "../api.js";
import { card, field, primary, secondary } from "../ui.js";
import { DEFAULT_PROFILE, ProfileFields, toProfile } from "./ProfileEditor.jsx";

const DEMO = { diet: "veg", allergens: ["peanut"], city: "Bengaluru", budget: 500 };

export default function AuthScreen({ onToken }) {
  const [mode, setMode] = useState("login");
  const [account, setAccount] = useState({ email: "", password: "", name: "" });
  const [profile, setProfile] = useState(DEFAULT_PROFILE);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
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
    <main className="flex min-h-screen items-center justify-center p-4">
      <div className={`${card} w-full max-w-md p-6`}>
        <h1 className="text-2xl font-bold">
          Twiggy <span className="text-orange-500">Genie</span>
        </h1>
        <p className="text-sm text-slate-500">Order safely, just by asking.</p>

        <button
          type="button"
          className={`${primary} mt-4 w-full`}
          disabled={busy}
          onClick={() => authenticate("/api/eval/token", DEMO)}
        >
          Try a demo account
          <span className="block text-xs font-normal">
            Vegetarian · peanut allergy · Bengaluru · ₹500
          </span>
        </button>

        <p className="my-4 text-center text-xs text-slate-400">or use your own</p>

        <form onSubmit={submit} className="flex flex-col gap-3">
          <label className="text-sm font-medium">
            Email
            <input type="email" required autoComplete="email" className={field} value={account.email} onChange={set("email")} />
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
          <button type="submit" className={secondary} disabled={busy}>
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
    </main>
  );
}
