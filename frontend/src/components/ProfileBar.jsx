import { useState } from "react";
import { rupees, secondary } from "../ui.js";
import ProfileEditor from "./ProfileEditor.jsx";

const Badge = ({ children, className = "bg-slate-100 text-slate-700" }) => (
  <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${className}`}>{children}</span>
);

export default function ProfileBar({ user, busy, onSaved, onSignOut }) {
  const [editing, setEditing] = useState(false);

  return (
    <header className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-100 shadow-sm bg-white px-4 py-2">
      <h1 className="mr-auto text-lg font-extrabold lg:mr-0">
        Twiggy <span className="text-orange-500">Genie</span>
      </h1>
      {/* a row of its own on narrow screens, so the badges are not squeezed */}
      <div className="order-last flex w-full min-w-0 flex-wrap items-center gap-1 lg:order-none lg:w-auto lg:flex-1">
        <span className="mr-1 truncate text-sm text-slate-600">
          {user.name || user.email || "Demo account"}
        </span>
        <Badge className="bg-emerald-50 text-emerald-800">✓ {user.diet}</Badge>
        {user.allergens.map((name) => (
          <Badge key={name} className="bg-emerald-50 text-emerald-800">
            ✓ no {name.replace("_", " ")}
          </Badge>
        ))}
        <Badge>{user.city}</Badge>
        <Badge>budget {rupees(user.budget)}</Badge>
      </div>
      <button type="button" className={secondary} disabled={busy} onClick={() => setEditing(true)}>
        Edit profile
      </button>
      <button type="button" className={secondary} onClick={onSignOut}>
        Log out
      </button>
      {editing && (
        <ProfileEditor
          user={user}
          onClose={() => setEditing(false)}
          onSaved={(next) => {
            setEditing(false);
            onSaved(next);
          }}
        />
      )}
    </header>
  );
}
