import { AlertTriangle, MapPin, RefreshCw, ShieldCheck, User } from "lucide-react";
import { useAuth } from "../../state/AuthContext";
import { ErrorBanner, LoadingSpinner } from "../common/UI";

export function ProfileView() {
  const { profile, isLoading, error, refreshProfile, clearError } = useAuth();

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
    <div className="mx-auto max-w-3xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-stone-900">Your Profile</h2>
          <p className="text-sm text-stone-600">
            Loaded directly from <code className="font-mono text-xs">GET /api/auth/me</code> using
            your in-memory Bearer token.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void refreshProfile()}
          disabled={isLoading}
          className="inline-flex items-center gap-2 rounded-lg border border-stone-300 bg-white px-3 py-2 text-sm font-medium text-stone-700 hover:bg-stone-50 disabled:opacity-50"
        >
          <RefreshCw className={`h-4 w-4 ${isLoading ? "animate-spin" : ""}`} aria-hidden="true" />
          Refresh
        </button>
      </div>

      {error ? (
        <ErrorBanner code={error.code} message={error.message} onDismiss={clearError} />
      ) : null}

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-stone-900">
            <User className="h-4 w-4 text-brand-600" aria-hidden="true" />
            Account & Dietary Profile
          </div>
          <dl className="space-y-2.5 text-sm">
            <div className="flex justify-between gap-3">
              <dt className="text-stone-500">User ID</dt>
              <dd className="truncate font-mono text-xs text-stone-800">{profile.id}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-stone-500">Session Type</dt>
              <dd className="font-medium text-stone-900">
                {profile.is_eval_user ? "Isolated Evaluation User" : "Standard User"}
              </dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-stone-500">Diet</dt>
              <dd className="rounded-full bg-brand-50 px-2.5 py-0.5 text-xs font-semibold uppercase text-brand-700">
                {profile.diet}
              </dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-stone-500">Default City</dt>
              <dd className="font-medium text-stone-900">{profile.default_city}</dd>
            </div>
            <div className="flex justify-between gap-3">
              <dt className="text-stone-500">Default Budget</dt>
              <dd className="font-medium text-stone-900">
                {profile.default_budget !== null ? `INR ${profile.default_budget}` : "Not set"}
              </dd>
            </div>
          </dl>
        </div>

        <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
          <div className="mb-3 flex items-center gap-2 text-sm font-semibold text-stone-900">
            <MapPin className="h-4 w-4 text-brand-600" aria-hidden="true" />
            Default Delivery Address
          </div>
          {profile.default_address ? (
            <div className="space-y-1.5 text-sm text-stone-700">
              <p className="font-medium text-stone-900">{profile.default_address.label}</p>
              <p>{profile.default_address.address_line}</p>
              <p className="text-stone-500">{profile.default_address.city}</p>
              <p className="font-mono text-xs text-stone-500">
                lat {profile.default_address.lat.toFixed(4)}, lng{" "}
                {profile.default_address.lng.toFixed(4)}
              </p>
            </div>
          ) : (
            <p className="text-sm text-stone-500">No default delivery address configured.</p>
          )}
        </div>
      </div>

      <div className="rounded-2xl border border-stone-200 bg-white p-5 shadow-xs">
        <h3 className="mb-3 text-sm font-semibold text-stone-900">Excluded Allergens</h3>
        {profile.allergens.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {profile.allergens.map((alg) => {
              const isUnverified = profile.unverified_allergens.includes(alg);
              return (
                <span
                  key={alg}
                  className={`rounded-full px-3 py-1 text-xs font-medium ring-1 ${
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
          <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 text-xs text-amber-900">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
            <span>
              <strong>Unverified allergen(s):</strong>{" "}
              {profile.unverified_allergens.join(", ")} are outside the 7-allergen dataset
              taxonomy. Empty allergen metadata never proves a dish is safe.
            </span>
          </div>
        ) : null}
      </div>

      <div className="flex items-start gap-2.5 rounded-2xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
        <p>
          <strong>Session security:</strong> Your Bearer JWT is stored exclusively in volatile React
          memory (never <code className="font-mono">localStorage</code> or{" "}
          <code className="font-mono">sessionStorage</code>). Refreshing the browser clears your
          session and any pending order confirmation ID.
        </p>
      </div>
    </div>
  );
}
