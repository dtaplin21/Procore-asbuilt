/** Persist the signed session when the WebView drops the cross-site cookie. */

const STORAGE_KEY = "qc_session";

export function readSessionToken(): string | null {
  try {
    const value = window.localStorage.getItem(STORAGE_KEY);
    return value && value.trim() ? value : null;
  } catch {
    return null;
  }
}

export function writeSessionToken(token: string | null | undefined): void {
  try {
    if (token && token.trim()) {
      window.localStorage.setItem(STORAGE_KEY, token);
      return;
    }
    window.localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* Private mode or blocked storage should not break sign-in. */
  }
}

export function clearSessionToken(): void {
  writeSessionToken(null);
}
