import { useState } from "react";
import {
  BellRing,
  LogOut,
  MapPin,
  MessageSquare,
  Package,
  ShieldCheck,
  ShoppingBag,
  Sparkles,
  Store,
  User,
} from "lucide-react";
import type { OrderResponse } from "../../api/types";
import { useAuth } from "../../state/AuthContext";
import { useCart } from "../../state/CartContext";
import { CartDrawer } from "../cart/CartDrawer";
import { ConfirmationModal } from "../cart/ConfirmationModal";
import { ChatView } from "../chat/ChatView";
import { OrdersView } from "../orders/OrdersView";
import { ProfileView } from "../profile/ProfileView";
import { DiscoveryView } from "../restaurants/DiscoveryView";

export type AppTab = "chat" | "restaurants" | "orders" | "profile";

const TABS: readonly { id: AppTab; label: string; icon: typeof MessageSquare }[] = [
  { id: "chat", label: "Genie Chat", icon: MessageSquare },
  { id: "restaurants", label: "Restaurants", icon: Store },
  { id: "orders", label: "Orders", icon: Package },
  { id: "profile", label: "Profile", icon: User },
];

export function AppShell() {
  const { profile, logout } = useAuth();
  const {
    itemCount,
    pendingConfirmationMeta,
    openCartDrawer,
    openConfirmationModal,
  } = useCart();
  const [activeTab, setActiveTab] = useState<AppTab>("profile");
  const [recentOrder, setRecentOrder] = useState<OrderResponse | null>(null);

  return (
    <div className="flex min-h-screen flex-col">
      <header className="sticky top-0 z-20 border-b border-stone-200/80 bg-white/85 backdrop-blur-xl">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6 lg:flex-nowrap">
          <div className="flex items-center gap-3">
            <div className="btn-brand flex h-10 w-10 shrink-0 items-center justify-center rounded-2xl text-white">
              <Sparkles className="h-5 w-5" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <h1 className="text-base font-extrabold tracking-tight text-stone-900 sm:text-lg">
                  Twiggy <span className="text-brand-600">Genie</span>
                </h1>
                <span className="hidden rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-emerald-700 ring-1 ring-emerald-200/80 xl:inline-flex">
                  MCP Protected
                </span>
              </div>
              <p className="flex flex-wrap items-center gap-x-1.5 text-xs text-stone-500">
                <MapPin className="h-3 w-3 shrink-0 text-brand-500" aria-hidden="true" />
                <span className="font-medium text-stone-700">{profile?.default_city}</span>
                <span>·</span>
                <span className="font-semibold uppercase text-brand-700">{profile?.diet}</span>
                {profile && profile.allergens.length > 0 ? (
                  <span className="hidden sm:inline">
                    · excl. {profile.allergens.join(", ")}
                  </span>
                ) : null}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 lg:order-3">
            {pendingConfirmationMeta ? (
              <button
                type="button"
                onClick={openConfirmationModal}
                className="hidden items-center gap-1.5 rounded-full bg-amber-50 px-3 py-1.5 text-xs font-semibold text-amber-900 ring-1 ring-amber-300/80 transition hover:bg-amber-100 sm:inline-flex"
              >
                <BellRing className="h-3.5 w-3.5 text-amber-600" aria-hidden="true" />
                Confirmation pending
              </button>
            ) : null}
            <button
              type="button"
              onClick={openCartDrawer}
              className={`inline-flex items-center gap-2 rounded-xl px-3.5 py-2 text-sm font-semibold transition ${
                itemCount > 0
                  ? "btn-brand text-white"
                  : "border border-stone-200 bg-white text-stone-800 hover:border-brand-300 hover:bg-brand-50/50"
              }`}
              aria-label={`Cart items: ${itemCount}`}
            >
              <ShoppingBag
                className={`h-4 w-4 ${itemCount > 0 ? "text-white" : "text-brand-600"}`}
                aria-hidden="true"
              />
              <span>{itemCount}</span>
            </button>
            <button
              type="button"
              onClick={logout}
              className="inline-flex items-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3 py-2 text-sm font-medium text-stone-700 transition hover:border-stone-300 hover:bg-stone-50"
            >
              <LogOut className="h-4 w-4 text-stone-500" aria-hidden="true" />
              <span className="hidden sm:inline">Sign Out</span>
            </button>
          </div>

          {/* Single responsive nav prevents duplicate controls in DOM/screen readers */}
          <nav
            aria-label="Primary navigation"
            className="order-3 flex w-full items-center gap-1 overflow-x-auto rounded-2xl bg-stone-100/90 p-1 ring-1 ring-stone-200/70 lg:order-2 lg:w-auto"
          >
            {TABS.map(({ id, label, icon: Icon }) => {
              const active = activeTab === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setActiveTab(id)}
                  className={`inline-flex flex-1 items-center justify-center gap-2 rounded-xl px-3.5 py-2 text-xs font-semibold whitespace-nowrap transition sm:text-sm lg:flex-none lg:px-4 ${
                    active
                      ? "bg-white text-brand-700 shadow-sm ring-1 ring-stone-200/70"
                      : "text-stone-600 hover:bg-white/60 hover:text-stone-900"
                  }`}
                >
                  <Icon
                    className={`h-4 w-4 shrink-0 ${active ? "text-brand-600" : "text-stone-400"}`}
                    aria-hidden="true"
                  />
                  {label}
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6 sm:py-8">
        <div key={activeTab} className="animate-fade-up">
          {activeTab === "profile" ? (
            <ProfileView onNavigateTab={(tab) => setActiveTab(tab)} />
          ) : null}
          {activeTab === "restaurants" ? <DiscoveryView /> : null}
          {activeTab === "orders" ? (
            <OrdersView
              recentlyPlacedOrder={recentOrder}
              onDismissRecentBanner={() => setRecentOrder(null)}
            />
          ) : null}
          {activeTab === "chat" ? (
            <ChatView onNavigateTab={(tab) => setActiveTab(tab)} />
          ) : null}
        </div>
      </main>

      <footer className="mt-auto border-t border-stone-200/70 bg-white/60">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-2 px-4 py-4 text-xs text-stone-500 sm:px-6">
          <p className="inline-flex items-center gap-1.5 font-medium text-stone-600">
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" aria-hidden="true" />
            Twiggy Genie · India AI Open Round 2
          </p>
          <p>
            Volatile memory-only auth · Server-enforced diet &amp; allergen safety · Two-step
            protection above ₹2,000
          </p>
        </div>
      </footer>

      <CartDrawer />
      <ConfirmationModal
        onOrderPlaced={(order) => {
          setRecentOrder(order);
          setActiveTab("orders");
        }}
      />
    </div>
  );
}
