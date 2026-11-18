import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { getToken, request, setToken } from "@/lib/api";

export interface User {
  id: string;
  email: string;
  full_name: string | null;
}

interface TokenResponse {
  access_token: string;
  user: User;
}

interface AuthState {
  user: User | null;
  token: string | null;
  loading: boolean;
  login: (email: string, password: string) => Promise<void>;
  signup: (email: string, password: string, fullName?: string) => Promise<void>;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [token, setTok] = useState<string | null>(getToken);
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState<boolean>(!!getToken());

  useEffect(() => {
    if (!token) {
      setLoading(false);
      return;
    }
    request<User>("/api/v1/auth/me")
      .then(setUser)
      .catch(() => {
        setToken(null);
        setTok(null);
      })
      .finally(() => setLoading(false));
  }, [token]);

  const accept = useCallback((r: TokenResponse) => {
    setToken(r.access_token);
    setTok(r.access_token);
    setUser(r.user);
  }, []);

  const login = useCallback(
    async (email: string, password: string) =>
      accept(
        await request<TokenResponse>("/api/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({ email, password }),
        }),
      ),
    [accept],
  );

  const signup = useCallback(
    async (email: string, password: string, fullName?: string) =>
      accept(
        await request<TokenResponse>("/api/v1/auth/signup", {
          method: "POST",
          body: JSON.stringify({ email, password, full_name: fullName || null }),
        }),
      ),
    [accept],
  );

  const logout = useCallback(() => {
    setToken(null);
    setTok(null);
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ user, token, loading, login, signup, logout }),
    [user, token, loading, login, signup, logout],
  );
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
