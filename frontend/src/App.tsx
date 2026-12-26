import { AuthScreen } from "./components/auth/AuthScreen";
import { AppShell } from "./components/layout/AppShell";
import { AuthProvider, useAuth } from "./state/AuthContext";
import { CartProvider } from "./state/CartContext";

function RootContent() {
  const { token, profile } = useAuth();
  if (!token || !profile) {
    return <AuthScreen />;
  }
  return <AppShell />;
}

export function App() {
  return (
    <AuthProvider>
      <CartProvider>
        <RootContent />
      </CartProvider>
    </AuthProvider>
  );
}
export default App;
