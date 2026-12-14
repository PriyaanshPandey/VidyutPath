import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { uxApi } from "./api";
import type { AuthUser, DemoAccount } from "./types";

interface AuthCtxValue {
  user: AuthUser | null;
  loading: boolean;
  demoMode: boolean;
  demoAccounts: DemoAccount[];
  refreshMe: () => Promise<void>;
  login: (username: string, password: string) => Promise<AuthUser>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthCtxValue | null>(null);

export const AuthProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [loading, setLoading] = useState(true);
  const [demoMode, setDemoMode] = useState(false);
  const [demoAccounts, setDemoAccounts] = useState<DemoAccount[]>([]);

  const refreshMe = useCallback(async () => {
    try {
      const me = await uxApi.getAuthMe();
      setUser(me.user);
      setDemoMode(me.demo_mode);
      if (me.demo_mode) {
        const da = await uxApi.getDemoAccounts().catch(() => ({ accounts: [] as DemoAccount[] }));
        setDemoAccounts(da.accounts);
      }
    } catch {
      setUser(null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void refreshMe();
  }, [refreshMe]);

  const login = useCallback(async (username: string, password: string) => {
    const res = await uxApi.login(username, password);
    setUser(res.user);
    return res.user;
  }, []);

  const logout = useCallback(async () => {
    await uxApi.logout();
    setUser(null);
  }, []);

  return (
    <AuthContext.Provider value={{ user, loading, demoMode, demoAccounts, refreshMe, login, logout }}>
      {children}
    </AuthContext.Provider>
  );
};

export function useAuth(): AuthCtxValue {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
