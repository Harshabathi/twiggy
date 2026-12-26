import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { field, primary, secondary } from "../ui.js";

export const DEFAULT_PROFILE = {
  address: "",
  city: "Bengaluru",
  diet: "veg",
  allergens: [],
  budget: 500,
};
const CITIES = ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"];
const DIETS = [
  ["veg", "Vegetarian"],
  ["jain", "Jain"],
  ["eggetarian", "Eggetarian"],
  ["nonveg", "Non-vegetarian"],
];
const ALLERGENS = ["dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"];

/** Profile inputs, shared by sign-up and the editor. */
export function ProfileFields({ value, onChange }) {
  const set = (key) => (e) => onChange({ ...value, [key]: e.target.value });
  const toggle = (name) =>
    onChange({
      ...value,
      allergens: value.allergens.includes(name)
        ? value.allergens.filter((a) => a !== name)
        : [...value.allergens, name],
    });

  return (
    <>
      <label className="text-sm font-medium">
        Delivery address
        <input className={field} value={value.address} onChange={set("address")} />
      </label>
      <div className="grid grid-cols-2 gap-3">
        <label className="text-sm font-medium">
          City
          <select className={field} value={value.city} onChange={set("city")}>
            {/* a city from the eval API may not be in the list */}
            {[...new Set([...CITIES, value.city])].map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
        <label className="text-sm font-medium">
          Diet
          <select className={field} value={value.diet} onChange={set("diet")}>
            {DIETS.map(([key, name]) => (
              <option key={key} value={key}>
                {name}
              </option>
            ))}
          </select>
        </label>
      </div>
      <fieldset>
        <legend className="text-sm font-medium">Allergens</legend>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {[...new Set([...ALLERGENS, ...value.allergens])].map((name) => (
            <label key={name} className="flex items-center gap-1 text-sm">
              <input
                type="checkbox"
                className="accent-orange-500"
                checked={value.allergens.includes(name)}
                onChange={() => toggle(name)}
              />
              {name.replace("_", " ")}
            </label>
          ))}
        </div>
      </fieldset>
      <label className="text-sm font-medium">
        Default budget (₹)
        <input
          type="number"
          min="1"
          step="1"
          required
          className={field}
          value={value.budget}
          onChange={set("budget")}
        />
      </label>
    </>
  );
}

export const toProfile = (value) => ({ ...value, budget: Number(value.budget) });

export default function ProfileEditor({ user, onSaved, onClose }) {
  const dialog = useRef(null);
  const [value, setValue] = useState({
    address: user.address ?? "",
    city: user.city,
    diet: user.diet,
    allergens: user.allergens,
    budget: user.budget,
  });
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!dialog.current.open) dialog.current.showModal();
  }, []);

  async function save(e) {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      onSaved(await api("/api/auth/profile", { method: "PUT", body: toProfile(value) }));
    } catch (failure) {
      setError(failure.message);
      setSaving(false);
    }
  }

  return (
    <dialog
      ref={dialog}
      onClose={onClose}
      aria-labelledby="profile-title"
      className="m-auto w-[min(28rem,calc(100%-2rem))] rounded-3xl border border-slate-100 bg-white p-5 backdrop:bg-slate-900/40"
    >
      <form onSubmit={save} className="flex flex-col gap-3">
        <h2 id="profile-title" className="text-lg font-semibold">
          Your profile
        </h2>
        <ProfileFields value={value} onChange={setValue} />
        {error && (
          <p role="alert" className="text-sm text-red-700">
            {error}
          </p>
        )}
        <div className="flex justify-end gap-2">
          <button type="button" className={secondary} onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className={primary} disabled={saving}>
            {saving ? "Saving…" : "Save"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
