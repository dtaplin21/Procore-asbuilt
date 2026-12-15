/**
 * Global auth / Procore connection error handling (one decision per code).
 */

import { ApiError } from "@/lib/errors";

const PROCORE_USER_ID_STORAGE_KEY = "procore_user_id";

export const PROCORE_AUTH_EXPIRED_EVENT = "procore-auth-expired";
export const AI_DEGRADED_EVENT = "ai-degraded";

let lastUnauthRedirectAt = 0;

export function clearClientSession(): void {
  try {
    window.localStorage.removeItem(PROCORE_USER_ID_STORAGE_KEY);
  } catch {
    /* ignore */
  }
}

/** Clear session and send the user to sign-in / settings once (debounced). */
export function redirectToSignInDebounced(): void {
  const now = Date.now();
  if (now - lastUnauthRedirectAt < 2000) return;
  lastUnauthRedirectAt = now;
  clearClientSession();
  const path = window.location.pathname || "/";
  if (path.startsWith("/settings")) return;
  window.location.assign("/settings");
}

export function notifyProcoreAuthExpired(): void {
  window.dispatchEvent(new CustomEvent(PROCORE_AUTH_EXPIRED_EVENT));
}

export function notifyAiDegraded(message: string): void {
  window.dispatchEvent(
    new CustomEvent(AI_DEGRADED_EVENT, { detail: { message } }),
  );
}

/**
 * Handle codes that need a global reaction.
 * Returns true when the error was fully handled (caller may skip local UI).
 */
export function handleGlobalApiError(error: unknown): boolean {
  if (!(error instanceof ApiError)) return false;

  if (error.code === "UNAUTHENTICATED") {
    redirectToSignInDebounced();
    return true;
  }

  if (error.code === "PROCORE_AUTH_EXPIRED") {
    // Do not log the user out — surface reconnect CTA.
    notifyProcoreAuthExpired();
    return false;
  }

  // PROCORE_NOT_CONNECTED: screens show Connect empty state, not a hard error toast.
  return false;
}

/** Reset debounce timers (tests only). */
export function __resetAuthErrorStateForTests(): void {
  lastUnauthRedirectAt = 0;
}
