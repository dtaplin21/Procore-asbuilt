import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

import { startNetworkReconnectListener } from "@/lib/network_reconnect";

/** Invalidate failed queries when the device comes back online (Capacitor or browser). */
export function useNetworkReconnect(): void {
  const queryClient = useQueryClient();

  useEffect(() => {
    let stop: (() => void) | undefined;
    let cancelled = false;

    void startNetworkReconnectListener(queryClient).then((dispose) => {
      if (cancelled) {
        dispose();
        return;
      }
      stop = dispose;
    });

    return () => {
      cancelled = true;
      stop?.();
    };
  }, [queryClient]);
}
