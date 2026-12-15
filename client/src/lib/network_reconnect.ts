/**
 * Job-site offline support: when connectivity returns, refetch queries that failed.
 * Uses @capacitor/network on native shells; falls back to window online/offline.
 */

import { Capacitor } from "@capacitor/core";
import type { QueryClient } from "@tanstack/react-query";

import { ApiError } from "@/lib/errors";

type StopFn = () => void;

function refetchFailedQueries(queryClient: QueryClient): void {
  void queryClient.invalidateQueries({
    refetchType: "all",
    predicate: (query) => {
      if (query.state.status !== "error") return false;
      const err = query.state.error;
      // Prefer network / retryable failures; still refresh any errored query.
      if (err instanceof ApiError) {
        return (
          err.isRetryable ||
          err.code === "NETWORK_OFFLINE" ||
          err.code === "NETWORK_ERROR"
        );
      }
      return true;
    },
  });
}

async function listenCapacitorNetwork(queryClient: QueryClient): Promise<StopFn> {
  const { Network } = await import("@capacitor/network");
  let wasOffline = !(await Network.getStatus()).connected;

  const handle = await Network.addListener("networkStatusChange", (status) => {
    if (status.connected && wasOffline) {
      refetchFailedQueries(queryClient);
    }
    wasOffline = !status.connected;
  });

  return () => {
    void handle.remove();
  };
}

function listenBrowserOnline(queryClient: QueryClient): StopFn {
  const onOnline = () => refetchFailedQueries(queryClient);
  window.addEventListener("online", onOnline);
  return () => window.removeEventListener("online", onOnline);
}

/** Start reconnect listeners. Returns a disposer. */
export async function startNetworkReconnectListener(
  queryClient: QueryClient,
): Promise<StopFn> {
  if (Capacitor.isNativePlatform()) {
    try {
      return await listenCapacitorNetwork(queryClient);
    } catch (err) {
      console.warn("capacitor_network_unavailable", err);
    }
  }
  return listenBrowserOnline(queryClient);
}

/** Test helper: same invalidation path as a reconnect. */
export function __refetchFailedQueriesForTests(queryClient: QueryClient): void {
  refetchFailedQueries(queryClient);
}
