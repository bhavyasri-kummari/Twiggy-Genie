import { useState } from "react";
import {
  LogOut,
  MessageSquare,
  Package,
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
    <div className="min-h-screen bg-stone-50">
      <header className="sticky top-0 z-20 border-b border-stone-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-4 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-brand-600 text-white">
              <Sparkles className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h1 className="text-base font-bold leading-tight text-stone-900">Twiggy Genie</h1>
              <p className="text-xs text-stone-500">
                {profile?.default_city} · <span className="uppercase">{profile?.diet}</span>
                {profile && profile.allergens.length > 0
                  ? ` · excl. ${profile.allergens.join(", ")}`
                  : ""}
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {pendingConfirmationMeta ? (
              <button
                type="button"
                onClick={openConfirmationModal}
                className="hidden rounded-full bg-amber-50 px-2.5 py-1 text-xs font-medium text-amber-800 ring-1 ring-amber-200 hover:bg-amber-100 sm:inline-flex"
              >
                Confirmation pending
              </button>
            ) : null}
            <button
              type="button"
              onClick={openCartDrawer}
              className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-stone-50 px-3 py-1.5 text-sm font-medium text-stone-800 hover:bg-stone-100"
              aria-label={`Cart items: ${itemCount}`}
            >
              <ShoppingBag className="h-4 w-4 text-brand-600" aria-hidden="true" />
              <span>{itemCount}</span>
            </button>
            <button
              type="button"
              onClick={logout}
              className="inline-flex items-center gap-1.5 rounded-lg border border-stone-200 bg-white px-3 py-1.5 text-sm font-medium text-stone-700 hover:bg-stone-50"
            >
              <LogOut className="h-4 w-4" aria-hidden="true" />
              <span className="hidden sm:inline">Sign Out</span>
            </button>
          </div>
        </div>

        <nav
          aria-label="Primary navigation"
          className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-4 pb-2"
        >
          {TABS.map(({ id, label, icon: Icon }) => {
            const active = activeTab === id;
            return (
              <button
                key={id}
                type="button"
                onClick={() => setActiveTab(id)}
                className={`inline-flex items-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium whitespace-nowrap transition ${
                  active
                    ? "bg-brand-50 text-brand-700 ring-1 ring-brand-200"
                    : "text-stone-600 hover:bg-stone-100 hover:text-stone-900"
                }`}
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
                {label}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6">
        {activeTab === "profile" ? <ProfileView /> : null}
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
      </main>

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
