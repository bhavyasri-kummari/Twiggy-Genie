import { useState, type FormEvent } from "react";
import {
  CheckCircle2,
  KeyRound,
  Lock,
  ShieldCheck,
  Sparkles,
  UserPlus,
  UtensilsCrossed,
} from "lucide-react";
import {
  DATASET_ALLERGEN_TAXONOMY,
  SUPPORTED_CITIES,
  SUPPORTED_DIETS,
  type DietType,
} from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { ErrorBanner } from "../common/UI";

const HIGHLIGHTS = [
  {
    title: "8 Official MCP Tools",
    text: "Search, menus, cart, preview, atomic place, track & cancel.",
  },
  {
    title: "Backend-Enforced Safety",
    text: "Strict diet & allergen rules verified on the server every step.",
  },
  {
    title: "Two-Step > ₹2,000 Protection",
    text: "Expiring single-use confirmations with explicit reconfirmation.",
  },
  {
    title: "Untrusted Data Isolation",
    text: "Merchant text is always escaped & blocked from steering the AI.",
  },
] as const;

export function AuthScreen() {
  const {
    createEvalProfile,
    registerAccount,
    loginAccount,
    signInWithToken,
    isLoading,
    error,
    clearError,
    health,
    healthError,
  } = useAuth();

  const [mode, setMode] = useState<"eval" | "login" | "signup" | "token">("eval");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [addressLine, setAddressLine] = useState("");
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

  const handleLoginSubmit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await loginAccount({ email, password });
      setPassword("");
    } catch {
      // Error surfaced via AuthContext error banner.
    }
  };

  const handleSignupSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const parsedBudget = budget.trim() ? Number.parseInt(budget.trim(), 10) : null;
    try {
      await registerAccount({
        email,
        password,
        diet,
        allergens: selectedAllergens,
        city,
        budget: parsedBudget && parsedBudget > 0 ? parsedBudget : null,
        address_line: addressLine.trim(),
      });
      setPassword("");
    } catch {
      // Error surfaced via AuthContext error banner.
    }
  };

  return (
    <div className="min-h-screen px-4 py-8 sm:px-6 lg:flex lg:items-center lg:py-12">
      <div className="mx-auto grid w-full max-w-6xl grid-cols-1 items-stretch gap-6 lg:grid-cols-12">
        {/* Left Hero Showcase Panel */}
        <section className="relative flex flex-col justify-between overflow-hidden rounded-3xl bg-gradient-to-br from-stone-950 via-stone-900 to-orange-950 p-7 text-white shadow-2xl sm:p-10 lg:col-span-6">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -top-24 -right-24 h-72 w-72 rounded-full bg-orange-500/25 blur-3xl"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -bottom-24 -left-16 h-64 w-64 rounded-full bg-amber-400/20 blur-3xl"
          />

          <div className="relative">
            <div className="inline-flex items-center gap-2.5">
              <div className="btn-brand flex h-12 w-12 items-center justify-center rounded-2xl text-white">
                <Sparkles className="h-6 w-6" aria-hidden="true" />
              </div>
              <div>
                <h1 className="text-2xl font-extrabold tracking-tight">Twiggy Genie</h1>
                <p className="text-xs font-medium text-orange-200/90">
                  India AI Open · Round 2
                </p>
              </div>
            </div>

            <h2 className="mt-8 text-3xl leading-tight font-extrabold tracking-tight sm:text-4xl">
              Smart food ordering,{" "}
              <span className="bg-gradient-to-r from-orange-300 via-amber-200 to-orange-400 bg-clip-text text-transparent">
                protected at every step.
              </span>
            </h2>
            <p className="mt-4 max-w-md text-sm leading-relaxed text-stone-300">
              Browse 120 restaurants and 3,000 dishes across 6 Indian cities — or ask Genie in plain
              language over authenticated MCP tools with deterministic safety guardrails.
            </p>

            <div className="mt-7 grid grid-cols-1 gap-3 sm:grid-cols-2">
              {HIGHLIGHTS.map((item) => (
                <div
                  key={item.title}
                  className="rounded-2xl border border-white/10 bg-white/5 p-3.5 backdrop-blur-sm"
                >
                  <p className="flex items-center gap-1.5 text-xs font-bold text-orange-200">
                    <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    {item.title}
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-stone-300">{item.text}</p>
                </div>
              ))}
            </div>
          </div>

          <div className="relative mt-8 flex flex-wrap items-center gap-3 border-t border-white/10 pt-5 text-xs text-stone-300">
            <span className="inline-flex items-center gap-2 rounded-full bg-white/10 px-3 py-1.5 backdrop-blur-sm">
              <span
                className={`h-2 w-2 rounded-full ${
                  health ? "bg-emerald-400 shadow-[0_0_8px_#34d399]" : "bg-amber-400"
                }`}
                aria-hidden="true"
              />
              {health ? (
                <span>
                  API online ({health.database_dialect}, tax {health.tax_rate_percent}%)
                </span>
              ) : (
                <span className="text-amber-200">
                  {healthError ?? "Checking backend status..."}
                </span>
              )}
            </span>
            <span className="inline-flex items-center gap-1.5 text-stone-400">
              <UtensilsCrossed className="h-3.5 w-3.5 text-orange-300" aria-hidden="true" />
              Veg · Jain · Eggetarian · Non-Veg
            </span>
          </div>
        </section>

        {/* Right Form Card */}
        <section className="surface-card animate-fade-up flex flex-col justify-center rounded-3xl p-6 sm:p-8 lg:col-span-6">
          <div className="mb-5">
            <h3 className="text-xl font-extrabold text-stone-900">Get Started</h3>
            <p className="mt-1 text-sm text-stone-500">
              Create an isolated demo session or verify an existing Bearer token.
            </p>
          </div>

          <div className="mb-5 grid grid-cols-2 gap-1.5 rounded-2xl bg-stone-100 p-1.5 ring-1 ring-stone-200/70 sm:grid-cols-4">
            <button
              type="button"
              onClick={() => {
                setMode("eval");
                clearError();
              }}
              className={`inline-flex items-center justify-center gap-1.5 rounded-xl px-2.5 py-2 text-xs font-semibold transition ${
                mode === "eval"
                  ? "bg-white text-stone-900 shadow-sm ring-1 ring-stone-200/70"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              <UserPlus
                className={`h-3.5 w-3.5 ${mode === "eval" ? "text-brand-600" : "text-stone-400"}`}
                aria-hidden="true"
              />
              Eval Profile
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("login");
                clearError();
              }}
              className={`inline-flex items-center justify-center gap-1.5 rounded-xl px-2.5 py-2 text-xs font-semibold transition ${
                mode === "login"
                  ? "bg-white text-stone-900 shadow-sm ring-1 ring-stone-200/70"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              Sign In
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("signup");
                clearError();
              }}
              className={`inline-flex items-center justify-center gap-1.5 rounded-xl px-2.5 py-2 text-xs font-semibold transition ${
                mode === "signup"
                  ? "bg-white text-stone-900 shadow-sm ring-1 ring-stone-200/70"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              Sign Up
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("token");
                clearError();
              }}
              className={`inline-flex items-center justify-center gap-1.5 rounded-xl px-2.5 py-2 text-xs font-semibold transition ${
                mode === "token"
                  ? "bg-white text-stone-900 shadow-sm ring-1 ring-stone-200/70"
                  : "text-stone-600 hover:text-stone-900"
              }`}
            >
              <KeyRound
                className={`h-3.5 w-3.5 ${mode === "token" ? "text-brand-600" : "text-stone-400"}`}
                aria-hidden="true"
              />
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
              <div className="rounded-2xl border border-amber-200/90 bg-amber-50/80 px-3.5 py-2.5 text-xs leading-relaxed text-amber-950">
                <strong>Evaluation / Demo Profile:</strong> Uses the challenge endpoint{" "}
                <code className="rounded bg-amber-100 px-1 py-0.5 font-mono text-[11px]">
                  POST /api/eval/token
                </code>{" "}
                to mint a fresh isolated user with its own cart and orders. This is not a production
                registration API.
              </div>

              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <label className="block text-sm">
                  <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                    Diet
                  </span>
                  <select
                    value={diet}
                    onChange={(e) => setDiet(e.target.value as DietType)}
                    className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2.5 text-sm font-medium text-stone-900 transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
                  >
                    {SUPPORTED_DIETS.map((d) => (
                      <option key={d} value={d}>
                        {d}
                      </option>
                    ))}
                  </select>
                </label>

                <label className="block text-sm">
                  <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                    City
                  </span>
                  <select
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2.5 text-sm font-medium text-stone-900 transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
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
                <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                  Default Budget (INR, optional)
                </span>
                <input
                  type="number"
                  min={1}
                  max={1000000}
                  value={budget}
                  onChange={(e) => setBudget(e.target.value)}
                  placeholder="500"
                  className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2.5 text-sm font-medium text-stone-900 transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
                />
              </label>

              <div>
                <span className="mb-2 block text-xs font-semibold uppercase tracking-wide text-stone-600">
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
                        className={`rounded-full px-3.5 py-1.5 text-xs font-semibold ring-1 transition ${
                          active
                            ? "bg-brand-600 text-white shadow-sm ring-brand-600"
                            : "bg-stone-50 text-stone-700 ring-stone-200 hover:border-brand-300 hover:bg-brand-50/60"
                        }`}
                      >
                        {alg}
                      </button>
                    );
                  })}
                </div>
                <div className="mt-3 flex gap-2">
                  <input
                    type="text"
                    value={customAllergen}
                    onChange={(e) => setCustomAllergen(e.target.value)}
                    placeholder="Add custom allergen (e.g. fish — flagged unverified)"
                    className="flex-1 rounded-xl border border-stone-300 px-3 py-2 text-xs transition focus:border-brand-500 focus:outline-none focus:ring-2 focus:ring-brand-100"
                  />
                  <button
                    type="button"
                    onClick={addCustomAllergen}
                    className="rounded-xl border border-stone-300 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 transition hover:bg-stone-50"
                  >
                    Add
                  </button>
                </div>
                {selectedAllergens.some((a) => !DATASET_ALLERGEN_TAXONOMY.includes(a)) ? (
                  <p className="mt-2 text-xs font-medium text-amber-800">
                    Custom allergens outside the 7-allergen dataset taxonomy are marked unverified.
                  </p>
                ) : null}
              </div>

              <button
                type="submit"
                disabled={isLoading || (health !== null && !health.eval_token_enabled)}
                className="btn-brand w-full rounded-xl px-4 py-3 text-sm font-bold text-white transition disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isLoading ? "Creating isolated profile..." : "Start Evaluation Session"}
              </button>
            </form>
          ) : mode === "login" ? (
            <form onSubmit={handleLoginSubmit} className="space-y-4">
              <label className="block text-sm">
                <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                  Email
                </span>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="you@example.com"
                  className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2.5 text-sm transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
                />
              </label>
              <label className="block text-sm">
                <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                  Password
                </span>
                <input
                  type="password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2.5 text-sm transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
                />
              </label>
              <button
                type="submit"
                disabled={isLoading}
                className="btn-brand w-full rounded-xl px-4 py-3 text-sm font-bold text-white transition disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isLoading ? "Signing in..." : "Sign In"}
              </button>
            </form>
          ) : mode === "signup" ? (
            <form onSubmit={handleSignupSubmit} className="space-y-3.5">
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <label className="block text-sm">
                  <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                    Email
                  </span>
                  <input
                    type="email"
                    required
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
                  />
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                    Password (8+ chars)
                  </span>
                  <input
                    type="password"
                    required
                    minLength={8}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="Minimum 8 characters"
                    className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
                  />
                </label>
              </div>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
                <label className="block text-sm">
                  <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                    Diet
                  </span>
                  <select
                    value={diet}
                    onChange={(e) => setDiet(e.target.value as DietType)}
                    className="w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 text-sm"
                  >
                    {SUPPORTED_DIETS.map((d) => (
                      <option key={d} value={d}>
                        {d}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                    City
                  </span>
                  <select
                    value={city}
                    onChange={(e) => setCity(e.target.value)}
                    className="w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 text-sm"
                  >
                    {SUPPORTED_CITIES.map((c) => (
                      <option key={c} value={c}>
                        {c}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="block text-sm">
                  <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                    Budget (INR)
                  </span>
                  <input
                    type="number"
                    min={1}
                    max={1000000}
                    value={budget}
                    onChange={(e) => setBudget(e.target.value)}
                    className="w-full rounded-xl border border-stone-300 bg-white px-2.5 py-2 text-sm"
                  />
                </label>
              </div>
              <label className="block text-sm">
                <span className="mb-1 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                  Delivery Address (optional)
                </span>
                <input
                  type="text"
                  maxLength={300}
                  value={addressLine}
                  onChange={(e) => setAddressLine(e.target.value)}
                  placeholder="Street, area, landmark"
                  className="w-full rounded-xl border border-stone-300 bg-white px-3 py-2 text-sm focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
                />
              </label>
              <button
                type="submit"
                disabled={isLoading}
                className="btn-brand w-full rounded-xl px-4 py-3 text-sm font-bold text-white transition disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isLoading ? "Creating account..." : "Create Account"}
              </button>
            </form>
          ) : (
            <form onSubmit={handleTokenSubmit} className="space-y-4">
              <label className="block text-sm">
                <span className="mb-1.5 block text-xs font-semibold uppercase tracking-wide text-stone-600">
                  Bearer JWT
                </span>
                <textarea
                  rows={5}
                  value={rawToken}
                  onChange={(e) => setRawToken(e.target.value)}
                  placeholder="Paste an existing Bearer token issued by the backend"
                  className="w-full rounded-xl border border-stone-300 bg-white px-3.5 py-2.5 font-mono text-xs transition focus:border-brand-500 focus:outline-none focus:ring-4 focus:ring-brand-100"
                />
              </label>
              <button
                type="submit"
                disabled={isLoading}
                className="btn-brand w-full rounded-xl px-4 py-3 text-sm font-bold text-white transition disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isLoading ? "Verifying token..." : "Verify & Continue"}
              </button>
            </form>
          )}

          <div className="mt-6 flex items-center gap-2.5 rounded-2xl bg-emerald-50/70 px-3.5 py-2.5 text-xs text-emerald-900 ring-1 ring-emerald-200/70">
            <Lock className="h-4 w-4 shrink-0 text-emerald-600" aria-hidden="true" />
            <span>
              <ShieldCheck className="mr-1 inline h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
              Your JWT and any order confirmation IDs are held strictly in volatile memory and
              never saved to browser storage.
            </span>
          </div>
        </section>
      </div>
    </div>
  );
}
