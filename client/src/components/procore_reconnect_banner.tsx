import { useEffect, useState } from "react";
import { Link } from "wouter";

import { PROCORE_AUTH_EXPIRED_EVENT } from "@/lib/auth_errors";

/** Non-blocking CTA when Procore tokens expire — does not log the user out. */
export function ProcoreReconnectBanner() {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const onExpired = () => setVisible(true);
    window.addEventListener(PROCORE_AUTH_EXPIRED_EVENT, onExpired);
    return () => window.removeEventListener(PROCORE_AUTH_EXPIRED_EVENT, onExpired);
  }, []);

  if (!visible) return null;

  return (
    <div
      role="status"
      data-testid="procore-reconnect-banner"
      className="flex items-center justify-between gap-3 border-b border-amber-200 bg-amber-50 px-4 py-2 text-sm text-amber-950"
    >
      <span>Procore authorization expired. Reconnect to keep syncing.</span>
      <div className="flex items-center gap-3">
        <Link href="/settings" className="font-medium underline">
          Reconnect Procore
        </Link>
        <button
          type="button"
          className="text-xs underline opacity-80"
          onClick={() => setVisible(false)}
        >
          Dismiss
        </button>
      </div>
    </div>
  );
}
