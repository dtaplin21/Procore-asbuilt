import { requestJson } from "@/lib/api/http";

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
};

export function fetchAuthSession(): Promise<AuthSession> {
  return requestJson<AuthSession>("/api/auth/session");
}

export function signUp(email: string, password: string): Promise<AuthResult> {
  return requestJson<AuthResult>("/api/auth/signup", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function signIn(email: string, password: string): Promise<AuthResult> {
  return requestJson<AuthResult>("/api/auth/signin", {
    method: "POST",
    body: JSON.stringify({ email, password }),
  });
}

export function signOut(): Promise<{ authenticated: boolean }> {
  return requestJson<{ authenticated: boolean }>("/api/auth/signout", {
    method: "POST",
  });
}
