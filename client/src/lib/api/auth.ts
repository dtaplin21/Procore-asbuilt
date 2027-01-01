import { requestJson } from "@/lib/api/http";
import { clearSessionToken, writeSessionToken } from "@/lib/session_token";

export type AuthCompany = {
  id: number;
  name: string;
  role: string;
};

export type AuthUser = {
  id: number;
  email: string;
};

export type AuthSession = {
  auth_required: boolean;
  authenticated: boolean;
  user: AuthUser | null;
  companies: AuthCompany[];
};

export type AuthResult = {
  authenticated: boolean;
  user: AuthUser;
  companies: AuthCompany[];
  session_token?: string;
};

function rememberSession(result: AuthResult): AuthResult {
  writeSessionToken(result.session_token);
  return result;
}

export async function fetchAuthSession(): Promise<AuthSession> {
  const session = await requestJson<AuthSession>("/api/auth/session");
  if (!session.authenticated) {
    clearSessionToken();
  }
  return session;
}

export async function signUp(email: string, password: string): Promise<AuthResult> {
  const result = await requestJson<AuthResult>("/api/auth/signup", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  return rememberSession(result);
}

export async function signIn(email: string, password: string): Promise<AuthResult> {
  const result = await requestJson<AuthResult>("/api/auth/signin", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
  return rememberSession(result);
}

export async function signOut(): Promise<{ authenticated: boolean }> {
  try {
    return await requestJson<{ authenticated: boolean }>("/api/auth/signout", {
      method: "POST",
    });
  } finally {
    clearSessionToken();
  }
}
