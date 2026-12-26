import { useState, type FormEvent } from "react";
import { KeyRound, ShieldCheck, Sparkles, UserPlus } from "lucide-react";
import {
  DATASET_ALLERGEN_TAXONOMY,
  SUPPORTED_CITIES,
  SUPPORTED_DIETS,
  type DietType,
} from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { ErrorBanner } from "../common/UI";

export function AuthScreen() {
  const { createEvalProfile, signInWithToken, isLoading, error, clearError, health, healthError } =
    useAuth();

  const [mode, setMode] = useState<"eval" | "token">("eval");
  const [diet, setDiet] = useState<DietType>("veg");
  const [city, setCity] = useState<string>("Bengaluru");
  const [selectedAllergens, setSelectedAllergens] = useState<string[]>([]);
  const [customAllergen, setCustomAllergen] = useState("");
  const [budget, setBudget] = useState("500");
  const [rawToken, setRawToken] = useState("");

  const toggleAllergen = (token: string) => {
    setSelectedAllergens((prev) =>
      prev.includes(token) ? prev.filter((item) => item !== token) : [...prev, token],
    );
  };

  const addCustomAllergen = () => {
    const normalized = customAllergen.trim().toLowerCase().replace(/[\s-]+/g, "_");
    if (!normalized) return;
    if (!selectedAllergens.includes(normalized)) {
      setSelectedAllergens((prev) => [...prev, normalized]);
    }
    setCustomAllergen("");
  };

  const handleEvalSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const parsedBudget = budget.trim() ? Number.parseInt(budget.trim(), 10) : null;
    try {
      await createEvalProfile({
        diet,
        allergens: selectedAllergens,
        city,
        budget: parsedBudget && parsedBudget > 0 ? parsedBudget : null,
      });
    } catch {
      // Error surfaced via AuthContext error banner.
    }
  };

  const handleTokenSubmit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await signInWithToken(rawToken);
      setRawToken("");
    } catch {
      // Error surfaced via AuthContext error banner.
    }
  };

  return (
    <div className="min-h-screen bg-stone-50 px-4 py-10">
      <div className="mx-auto max-w-xl">
        <div className="mb-8 text-center">
          <div className="mx-auto mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-brand-600 text-white shadow-sm">
            <Sparkles className="h-6 w-6" aria-hidden="true" />
          </div>
          <h1 className="text-2xl font-bold tracking-tight text-stone-900">Twiggy Genie</h1>
          <p className="mt-1 text-sm text-stone-600">
            AI-powered food ordering with backend-enforced safety and MCP tools
          </p>
          <div className="mt-3 inline-flex items-center gap-2 rounded-full bg-white px-3 py-1 text-xs ring-1 ring-stone-200">
            <span
              className={`h-2 w-2 rounded-full ${health ? "bg-emerald-500" : "bg-amber-500"}`}
              aria-hidden="true"
            />
            {health ? (
              <span className="text-stone-700">
                API online ({health.database_dialect}, tax {health.tax_rate_percent}%)
              </span>
            ) : (
              <span className="text-amber-800">{healthError ?? "Checking backend status..."}</span>
            )}
          </div>
        </div>

        <div className="rounded-2xl border border-stone-200 bg-white p-6 shadow-sm">
          <div className="mb-5 grid grid-cols-2 gap-2 rounded-xl bg-stone-100 p-1">
            <button
              type="button"
              onClick={() => {
                setMode("eval");
                clearError();
              }}
              className={`inline-flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition ${
                mode === "eval"
                  ? "bg-white text-stone-900 shadow-xs"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              <UserPlus className="h-4 w-4" aria-hidden="true" />
              Eval Profile
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("token");
                clearError();
              }}
              className={`inline-flex items-center justify-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition ${
                mode === "token"
                  ? "bg-white text-stone-900 shadow-xs"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              <KeyRound className="h-4 w-4" aria-hidden="true" />
              Existing Token
            </button>
          </div>

          {error ? (
            <div className="mb-4">
              <ErrorBanner code={error.code} message={error.message} onDismiss={clearError} />
            </div>
          ) : null}

          {mode === "eval" ? (
            <form onSubmit={handleEvalSubmit} className="space-y-4">
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900">
                <strong>Evaluation / Demo Profile:</strong> Uses the challenge endpoint{" "}
                <code className="font-mono">POST /api/eval/token</code> to mint a fresh isolated
                user with its own cart and orders. This is not a production registration API.
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <label className="block text-sm">
                  <span className="mb-1 block font-medium text-stone-700">Diet</span>
                  <select
                    value={diet}
                    onChange={(e) => setDiet(e.target.value as DietType)}
                    className="w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100"
                  >
                    {SUPPORTED_DIETS.map((d) => (
                      <option key={d} value={d}>
                        {d}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block text-sm">
                  <span className="mb-1 block font-medium text-stone-700">City</span>
                  <select
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    className="w-full rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100"
                  >
                    {SUPPORTED_CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
              </div>

              <label className="block text-sm">
                <span className="mb-1 block font-medium text-stone-700">
                  Default Budget (INR, optional)
                </span>
                <input
                  type="number"
                  min={1}
                  max={1000000}
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  placeholder="500"
                  className="w-full rounded-lg border border-stone-300 px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100"
                />
              </label>

              <div>
                <span className="mb-1.5 block text-sm font-medium text-stone-700">
                  Allergens to Exclude
                </span>
                <div className="flex flex-wrap gap-2">
                  {DATASET_ALLERGEN_TAXONOMY.map((alg) => {
                    const active = selectedAllergens.includes(alg);
                    return (
                      <button
                        key={alg}
                        type="button"
                        onClick={() => toggleAllergen(alg)}
                        className={`rounded-full px-3 py-1 text-xs font-medium ring-1 transition ${
                          active
                            ? "bg-brand-600 text-white ring-brand-600"
                            : "bg-stone-50 text-stone-700 ring-stone-200 hover:bg-stone-100"
                        }`}
                      >
                        {alg}
                      </button>
                    );
                  })}
                </div>
                <div className="mt-2.5 flex gap-2">
                  <input
                    type="text"
                    value={customAllergen}
                    onChange={(e) => setCustomAllergen(e.target.value)}
                    placeholder="Add custom allergen (e.g. fish — flagged unverified)"
                    className="flex-1 rounded-lg border border-stone-300 px-3 py-1.5 text-xs focus:border-brand-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={addCustomAllergen}
                    className="rounded-lg border border-stone-300 bg-white px-3 py-1.5 text-xs font-medium text-stone-700 hover:bg-stone-50"
                  >
                    Add
                  </button>
                </div>
                {selectedAllergens.some((a) => !DATASET_ALLERGEN_TAXONOMY.includes(a)) ? (
                  <p className="mt-1.5 text-xs text-amber-700">
                    Custom allergens outside the 7-allergen dataset taxonomy are marked unverified.
                  </p>
                ) : null}
              </div>

              <button
                type="submit"
                disabled={isLoading || (health !== null && !health.eval_token_enabled)}
                className="w-full rounded-xl bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:opacity-50"
              >
                {isLoading ? "Creating isolated profile..." : "Start Evaluation Session"}
              </button>
            </form>
          ) : (
            <form onSubmit={handleTokenSubmit} className="space-y-4">
              <label className="block text-sm">
                <span className="mb-1 block font-medium text-stone-700">Bearer JWT</span>
                <textarea
                  rows={4}
                  value={rawToken}
                  onChange={(e) => setRawToken(e.target.value)}
                  placeholder="Paste an existing Bearer token issued by the backend"
                  className="w-full rounded-lg border border-stone-300 px-3 py-2 font-mono text-xs focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100"
                />
              </label>
              <button
                type="submit"
                disabled={isLoading}
                className="w-full rounded-xl bg-brand-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-brand-700 disabled:opacity-50"
              >
                {isLoading ? "Verifying token..." : "Verify & Continue"}
              </button>
            </form>
          )}

          <div className="mt-5 flex items-center gap-2 border-t border-stone-100 pt-4 text-xs text-stone-500">
            <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            <span>
              Your JWT and any order confirmation IDs are held strictly in volatile memory and
              never saved to browser storage.
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
