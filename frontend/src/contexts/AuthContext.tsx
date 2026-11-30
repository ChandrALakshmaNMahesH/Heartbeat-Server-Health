import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, setUnauthorizedHandler, tokenStore } from "@/api/client";
import type { Me } from "@/types";

interface AuthState {
  user: Me | null;
  loading: boolean;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => Promise<void>;
  can: (permission: string) => boolean;
  isSuper: boolean;
}

const Ctx = createContext<AuthState | null>(null);

/** Who signed out explicitly in this tab. A different person signing in next must not be
 *  sent to the previous user's last page (it may be one they are not allowed to see). */
const SIGNED_OUT_KEY = "ma_signed_out_user";
export const lastSignedOutUser = (): string | null => {
  try { return sessionStorage.getItem(SIGNED_OUT_KEY); } catch { return null; }
};

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    if (!tokenStore.get()) { setUser(null); setLoading(false); return; }
    try {
      const r = await api.get<Me>("/auth/me");
      setUser(r.data);
    } catch {
      tokenStore.clear();
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => setUser(null));
    void refresh();
  }, [refresh]);

  const login = useCallback(async (username: string, password: string) => {
    const r = await api.post("/auth/login", { username, password });
    tokenStore.set(r.data.access_token);
    await refresh();
  }, [refresh]);

  const logout = useCallback(async () => {
    try { if (user) sessionStorage.setItem(SIGNED_OUT_KEY, user.username); } catch { /* storage unavailable */ }
    try { await api.post("/auth/logout"); } catch { /* token may already be invalid */ }
    try { sessionStorage.removeItem("ma.intro.shown"); } catch { /* ignore */ }
    tokenStore.clear();
    setUser(null);
  }, [user]);

  const value = useMemo<AuthState>(() => ({
    user, loading, login, logout, refresh,
    can: (p: string) => !!user?.permissions.includes(p),
    isSuper: user?.role === "SUPER_ADMIN",
  }), [user, loading, login, logout, refresh]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth outside AuthProvider");
  return v;
}
