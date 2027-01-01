import { Capacitor } from "@capacitor/core";
import { useEffect, useState } from "react";

import { apiFetch } from "@/lib/api/http";

function needsAuthenticatedMedia(url: string): boolean {
  if (!Capacitor.isNativePlatform()) return false;
  return url.includes("/api/");
}

/** Load API images through fetch so the iPad can send the persisted session. */
export function useAuthenticatedSrc(url: string | null | undefined): string {
  const [src, setSrc] = useState(() =>
    url && !needsAuthenticatedMedia(url) ? url : "",
  );

  useEffect(() => {
    if (!url) {
      setSrc("");
      return;
    }
    if (!needsAuthenticatedMedia(url)) {
      setSrc(url);
      return;
    }

    let objectUrl = "";
    let cancelled = false;
    setSrc("");

    void apiFetch(url)
      .then(async (response) => {
        if (!response.ok) {
          throw new Error("media request failed");
        }
        const blob = await response.blob();
        objectUrl = URL.createObjectURL(blob);
        if (!cancelled) setSrc(objectUrl);
      })
      .catch(() => {
        if (!cancelled) setSrc("");
      });

    return () => {
      cancelled = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url]);

  return src;
}
