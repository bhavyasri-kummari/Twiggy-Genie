import { useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowRight,
  MapPin,
  MessageSquare,
  Package,
  Pencil,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Store,
  User,
  Wallet,
} from "lucide-react";
import {
  DATASET_ALLERGEN_TAXONOMY,
  SUPPORTED_CITIES,
  SUPPORTED_DIETS,
  type DietType,
} from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { ErrorBanner, LoadingSpinner } from "../common/UI";

export function ProfileView({
  onNavigateTab,
}: {
  onNavigateTab?: (tab: "chat" | "restaurants" | "orders") => void;
}) {
  const { profile, isLoading, error, refreshProfile, saveProfilePreferences, clearError } =
    useAuth();
  const [editing, setEditing] = useState(false);
  const [editDiet, setEditDiet] = useState<DietType>("veg");
  const [editCity, setEditCity] = useState("Bengaluru");
  const [editBudget, setEditBudget] = useState("");
  const [editAllergens, setEditAllergens] = useState<string[]>([]);
  const [savedNotice, setSavedNotice] = useState(false);

  const startEditing = () => {
    if (!profile) return;
    setEditDiet(profile.diet);
    setEditCity(profile.default_city);
    setEditBudget(profile.default_budget !== null ? String(profile.default_budget) : "");
    setEditAllergens([...profile.allergens]);
    setSavedNotice(false);
    setEditing(true);
  };

  const toggleEditAllergen = (alg: string) => {
    setEditAllergens((prev) =>
      prev.includes(alg) ? prev.filter((item) => item !== alg) : [...prev, alg],
    );
  };

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    const parsedBudget = editBudget.trim() ? Number.parseInt(editBudget.trim(), 10) : null;
    try {
      await saveProfilePreferences({
        diet: editDiet,
        default_city: editCity,
        default_budget: parsedBudget && parsedBudget > 0 ? parsedBudget : null,
        allergens: editAllergens,
      });
      setEditing(false);
      setSavedNotice(true);
    } catch {
      // Surfaced via AuthContext error banner.
    }
  };

  if (isLoading && !profile) {
    return <LoadingSpinner label="Loading authenticated profile..." />;
  }

  if (!profile) {
    return (
      <ErrorBanner
        code={error?.code ?? "PROFILE_UNAVAILABLE"}
        message={error?.message ?? "No authenticated profile is loaded."}
      />
    );
  }

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Welcome Banner */}
      <section className="relative overflow-hidden rounded-3xl bg-gradient-to-br from-stone-950 via-stone-900 to-orange-950 p-6 text-white shadow-xl sm:p-8">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-20 -right-16 h-60 w-60 rounded-full bg-orange-500/25 blur-3xl"
        />
        <div className="relative flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-2">
            <span className="inline-flex items-center gap-1.5 rounded-full bg-white/10 px-3 py-1 text-xs font-semibold text-orange-200 ring-1 ring-white/15">
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              Active Session · {profile.default_city}
            </span>
            <h2 className="text-2xl font-extrabold tracking-tight sm:text-3xl">Your Profile</h2>
            <p className="max-w-xl text-sm text-stone-300">
              Loaded directly from{" "}
              <code className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-xs text-orange-200">
                GET /api/auth/me
              </code>{" "}
              using your in-memory Bearer token.
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={startEditing}
              className="inline-flex items-center gap-2 rounded-xl bg-white/15 px-4 py-2.5 text-sm font-semibold text-white ring-1 ring-white/25 backdrop-blur-sm transition hover:bg-white/25"
            >
              <Pencil className="h-4 w-4" aria-hidden="true" />
              Edit Preferences
            </button>
            <button
              type="button"
              onClick={() => void refreshProfile()}
              disabled={isLoading}
              className="inline-flex items-center gap-2 rounded-xl bg-white/10 px-4 py-2.5 text-sm font-semibold text-white ring-1 ring-white/20 backdrop-blur-sm transition hover:bg-white/20 disabled:opacity-50"
            >
              <RefreshCw className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`} aria-hidden="true" />
              Refresh
            </button>
          </div>
        </div>

        {/* Stat pills */}
        <div className="relative mt-6 grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-2xl bg-white/8 px-4 py-3 ring-1 ring-white/10">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-400">
              Dietary Mode
            </p>
            <p className="mt-0.5 text-lg font-extrabold uppercase text-orange-200">
              {profile.diet}
            </p>
          </div>
          <div className="rounded-2xl bg-white/8 px-4 py-3 ring-1 ring-white/10">
            <p className="text-[11px] font-semibold uppercase tracking-wider text-stone-400">
              Excluded Allergens
            </p>
            <p className="mt-0.5 text-lg font-extrabold text-white">
              {profile.allergens.length > 0 ? profile.allergens.length : "None"}
            </p>
          </div>
          <div className="rounded-2xl bg-white/8 px-4 py-3 ring-1 ring-white/10">
            <p className="flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-stone-400">
              <Wallet className="h-3.5 w-3.5" aria-hidden="true" />
              Default Budget
            </p>
            <p className="mt-0.5 text-lg font-extrabold text-white">
              {profile.default_budget !== null ? `INR ${profile.default_budget}` : "Not set"}
            </p>
          </div>
        </div>
      </section>

      {/* Quick Action Cards */}
      {onNavigateTab ? (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
          <button
            type="button"
            onClick={() => onNavigateTab("chat")}
            className="surface-card surface-card-hover group flex items-center justify-between gap-3 rounded-2xl p-5 text-left"
          >
            <div className="flex items-center gap-3.5">
              <div className="btn-brand flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl text-white">
                <MessageSquare className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <p className="text-sm font-bold text-stone-900">Ask Genie</p>
                <p className="text-xs text-stone-500">Order safely with AI chat</p>
              </div>
            </div>
            <ArrowRight className="h-4 w-4 text-stone-400 transition group-hover:translate-x-1 group-hover:text-brand-600" />
          </button>

          <button
            type="button"
            onClick={() => onNavigateTab("restaurants")}
            className="surface-card surface-card-hover group flex items-center justify-between gap-3 rounded-2xl p-5 text-left"
          >
            <div className="flex items-center gap-3.5">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-emerald-500 to-teal-600 text-white shadow-sm">
                <Store className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <p className="text-sm font-bold text-stone-900">Explore Menus</p>
                <p className="text-xs text-stone-500">Spots in {profile.default_city}</p>
              </div>
            </div>
            <ArrowRight className="h-4 w-4 text-stone-400 transition group-hover:translate-x-1 group-hover:text-emerald-600" />
          </button>

          <button
            type="button"
            onClick={() => onNavigateTab("orders")}
            className="surface-card surface-card-hover group flex items-center justify-between gap-3 rounded-2xl p-5 text-left"
          >
            <div className="flex items-center gap-3.5">
              <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-2xl bg-gradient-to-br from-sky-500 to-indigo-600 text-white shadow-sm">
                <Package className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <p className="text-sm font-bold text-stone-900">Track Orders</p>
                <p className="text-xs text-stone-500">Status, ETAs &amp; cancellation</p>
              </div>
            </div>
            <ArrowRight className="h-4 w-4 text-stone-400 transition group-hover:translate-x-1 group-hover:text-sky-600" />
          </button>
        </div>
      ) : null}

      {error ? (
        <ErrorBanner code={error.code} message={error.message} onDismiss={clearError} />
      ) : null}

      {savedNotice ? (
        <div
          role="status"
          className="rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs font-semibold text-emerald-900"
        >
          Profile preferences updated on the backend.
        </div>
      ) : null}

      {editing ? (
        <form
          onSubmit={handleSave}
          className="surface-card space-y-4 rounded-2xl border-brand-200 p-5"
        >
          <h3 className="text-sm font-bold text-stone-900">Edit Dietary Preferences</h3>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="block text-xs">
              <span className="mb-1 block font-semibold text-stone-700">Diet</span>
              <select
                value={editDiet}
                onChange={(e) => setEditDiet(e.target.value as DietType)}
                className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm"
              >
                {SUPPORTED_DIETS.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs">
              <span className="mb-1 block font-semibold text-stone-700">Default City</span>
              <select
                value={editCity}
                onChange={(e) => setEditCity(e.target.value)}
                className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm"
              >
                {SUPPORTED_CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </label>
            <label className="block text-xs">
              <span className="mb-1 block font-semibold text-stone-700">Budget (INR)</span>
              <input
                type="number"
                min={1}
                max={1000000}
                value={editBudget}
                onChange={(e) => setEditBudget(e.target.value)}
                placeholder="Optional"
                className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm"
              />
            </label>
          </div>
          <div>
            <span className="mb-2 block text-xs font-semibold text-stone-700">Allergens</span>
            <div className="flex flex-wrap gap-2">
              {DATASET_ALLERGEN_TAXONOMY.map((alg) => {
                const active = editAllergens.includes(alg);
                return (
                  <button
                    key={alg}
                    type="button"
                    onClick={() => toggleEditAllergen(alg)}
                    className={`rounded-full px-3 py-1 text-xs font-semibold ring-1 transition ${
                      active
                        ? "bg-brand-600 text-white ring-brand-600"
                        : "bg-stone-50 text-stone-700 ring-stone-200 hover:bg-brand-50/60"
                    }`}
                  >
                    {alg}
                  </button>
                );
              })}
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setEditing(false)}
              className="rounded-xl border border-stone-300 bg-white px-4 py-2 text-xs font-semibold text-stone-700 hover:bg-stone-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isLoading}
              className="btn-brand rounded-xl px-4 py-2 text-xs font-bold text-white disabled:opacity-50"
            >
              Save Preferences
            </button>
          </div>
        </form>
      ) : null}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="surface-card rounded-2xl p-5">
          <div className="mb-4 flex items-center gap-2.5 text-sm font-bold text-stone-900">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-brand-50 text-brand-600">
              <User className="h-4 w-4" aria-hidden="true" />
            </span>
            Account &amp; Dietary Profile
          </div>
          <dl className="space-y-3 text-sm">
            <div className="flex items-center justify-between gap-3 border-b border-stone-100 pb-2.5">
              <dt className="text-stone-500">User ID</dt>
              <dd className="truncate font-mono text-xs text-stone-800">{profile.id}</dd>
            </div>
            <div className="flex items-center justify-between gap-3 border-b border-stone-100 pb-2.5">
              <dt className="text-stone-500">Session Type</dt>
              <dd className="font-semibold text-stone-900">
                {profile.is_eval_user ? "Isolated Evaluation User" : "Standard User"}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-3 border-b border-stone-100 pb-2.5">
              <dt className="text-stone-500">Diet</dt>
              <dd className="rounded-full bg-brand-50 px-3 py-0.5 text-xs font-bold uppercase text-brand-700 ring-1 ring-brand-200/80">
                {profile.diet}
              </dd>
            </div>
            <div className="flex items-center justify-between gap-3 border-b border-stone-100 pb-2.5">
              <dt className="text-stone-500">Default City</dt>
              <dd className="font-semibold text-stone-900">{profile.default_city}</dd>
            </div>
            <div className="flex items-center justify-between gap-3">
              <dt className="text-stone-500">Default Budget</dt>
              <dd className="font-semibold text-stone-900">
                {profile.default_budget !== null ? `INR ${profile.default_budget}` : "Not set"}
              </dd>
            </div>
          </dl>
        </div>

        <div className="surface-card rounded-2xl p-5">
          <div className="mb-4 flex items-center gap-2.5 text-sm font-bold text-stone-900">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-brand-50 text-brand-600">
              <MapPin className="h-4 w-4" aria-hidden="true" />
            </span>
            Default Delivery Address
          </div>
          {profile.default_address ? (
            <div className="space-y-2 rounded-2xl bg-stone-50/90 p-4 text-sm text-stone-700 ring-1 ring-stone-200/70">
              <p className="font-bold text-stone-900">{profile.default_address.label}</p>
              <p>{profile.default_address.address_line}</p>
              <p className="font-medium text-stone-600">{profile.default_address.city}</p>
              <p className="pt-1 font-mono text-xs text-stone-500">
                lat {profile.default_address.lat.toFixed(4)}, lng{" "}
                {profile.default_address.lng.toFixed(4)}
              </p>
            </div>
          ) : (
            <p className="text-sm text-stone-500">No default delivery address configured.</p>
          )}
        </div>
      </div>

      <div className="surface-card rounded-2xl p-5">
        <h3 className="mb-3 text-sm font-bold text-stone-900">Excluded Allergens</h3>
        {profile.allergens.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {profile.allergens.map((alg) => {
              const isUnverified = profile.unverified_allergens.includes(alg);
              return (
                <span
                  key={alg}
                  className={`rounded-full px-3.5 py-1 text-xs font-semibold ring-1 ${
                    isUnverified
                      ? "bg-amber-50 text-amber-800 ring-amber-200"
                      : "bg-stone-100 text-stone-800 ring-stone-200"
                  }`}
                >
                  {alg}
                  {isUnverified ? " (unverified)" : ""}
                </span>
              );
            })}
          </div>
        ) : (
          <p className="text-sm text-stone-500">No allergens excluded in your profile.</p>
        )}

        {profile.unverified_allergens.length > 0 ? (
          <div className="mt-3.5 flex items-start gap-2 rounded-2xl border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-900">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
            <span>
              <strong>Unverified allergen(s):</strong>{" "}
              {profile.unverified_allergens.join(", ")} are outside the 7-allergen dataset
              taxonomy. Empty allergen metadata never proves a dish is safe.
            </span>
          </div>
        ) : null}
      </div>

      <div className="flex items-start gap-3 rounded-2xl border border-emerald-200/90 bg-emerald-50/80 px-4 py-3.5 text-xs text-emerald-900">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
        <p className="leading-relaxed">
          <strong>Session security:</strong> Your Bearer JWT is stored exclusively in volatile React
          memory (never <code className="font-mono">localStorage</code> or{" "}
          <code className="font-mono">sessionStorage</code>). Refreshing the browser clears your
          session and any pending order confirmation ID.
        </p>
      </div>
    </div>
  );
}
