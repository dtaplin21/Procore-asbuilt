import { useEffect, useState } from "react";

import { AI_DEGRADED_EVENT } from "@/lib/auth_errors";

/** Non-blocking notice when a response includes meta.degraded. */
export function AiDegradedBanner() {
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    const onDegraded = (event: Event) => {
      const detail = (event as CustomEvent<{ message?: string }>).detail;
      setMessage(
        detail?.message?.trim() ||
          "AI service used a fallback; results may be less accurate.",
      );
    };
    window.addEventListener(AI_DEGRADED_EVENT, onDegraded);
    return () => window.removeEventListener(AI_DEGRADED_EVENT, onDegraded);
  }, []);

  if (!message) return null;

  return (
    <div
      role="status"
      data-testid="ai-degraded-banner"
      className="flex items-center justify-between gap-3 border-b border-sky-200 bg-sky-50 px-4 py-2 text-sm text-sky-950"
    >
      <span>{message}</span>
      <button
        type="button"
        className="text-xs underline opacity-80"
        onClick={() => setMessage(null)}
      >
        Dismiss
      </button>
    </div>
  );
}
