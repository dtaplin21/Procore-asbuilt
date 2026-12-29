import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import {
  fetchAuthSession,
  signIn as signInRequest,
  signOut as signOutRequest,
  signUp as signUpRequest,
  type AuthCompany,
  type AuthSession,
  type AuthUser,
} from "@/lib/api/auth";

export type AuthContextValue = {
  loading: boolean;
  authRequired: boolean;
  authenticated: boolean;
  user: AuthUser | null;
  companies: AuthCompany[];
  isAdmin: boolean;
  refresh: () => Promise<void>;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
};

const defaultAuth: AuthContextValue = {
  loading: false,
  authRequired: false,
  authenticated: false,
  user: null,
  companies: [],
  isAdmin: true,
  refresh: async () => undefined,
  signIn: async () => undefined,
  signUp: async () => undefined,
  signOut: async () => undefined,
};

const AuthContext = createContext<AuthContextValue>(defaultAuth);

function adminFromCompanies(companies: AuthCompany[]): boolean {
  return companies.some((company) => company.role === "admin");
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [loading, setLoading] = useState(true);
  const [session, setSession] = useState<AuthSession>({
    auth_required: false,
    authenticated: false,
    user: null,
    companies: [],
  });

  const applySession = useCallback((next: AuthSession) => {
    setSession(next);
  }, []);

  const refresh = useCallback(async () => {
    const next = await fetchAuthSession();
    applySession(next);
  }, [applySession]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const next = await fetchAuthSession();
        if (!cancelled) applySession(next);
      } catch {
        if (!cancelled) {
          applySession({
            auth_required: true,
            authenticated: false,
            user: null,
            companies: [],
          });
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [applySession]);

  const signIn = useCallback(
    async (email: string, password: string) => {
      await signInRequest(email, password);
      await refresh();
    },
    [refresh],
  );

  const signUp = useCallback(
    async (email: string, password: string) => {
      await signUpRequest(email, password);
      await refresh();
    },
    [refresh],
  );

  const signOut = useCallback(async () => {
    await signOutRequest();
    await refresh();
  }, [refresh]);

  const value = useMemo<AuthContextValue>(
    () => ({
      loading,
      authRequired: session.auth_required,
      authenticated: session.authenticated,
      user: session.user,
      companies: session.companies,
      isAdmin: session.auth_required ? adminFromCompanies(session.companies) : true,
      refresh,
      signIn,
      signUp,
      signOut,
    }),
    [loading, session, refresh, signIn, signUp, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}

export function AuthGate({ children }: { children: ReactNode }) {
  const { loading, authRequired, authenticated } = useAuth();
  if (loading) {
    return (
      <div className="flex min-h-dvh items-center justify-center bg-muted/30 text-sm text-muted-foreground">
        Checking sign-in…
      </div>
    );
  }
  if (authRequired && !authenticated) {
    return null;
  }
  return <>{children}</>;
}
