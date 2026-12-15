import {
  MutationCache,
  QueryCache,
  QueryClient,
  QueryFunction,
} from "@tanstack/react-query";

import { apiRequest as httpApiRequest, requestJson } from "@/lib/api/http";
import { handleGlobalApiError } from "@/lib/auth_errors";
import { ApiError, getErrorMessage } from "@/lib/errors";
import { toast } from "@/hooks/use-toast";

export async function apiRequest(
  method: string,
  url: string,
  data?: unknown | undefined,
): Promise<Response> {
  return httpApiRequest(method, url, {
    headers: data ? { "Content-Type": "application/json" } : {},
    body: data ? JSON.stringify(data) : undefined,
  });
}

/** @deprecated Auth is handled globally via QueryCache/MutationCache onError. */
type UnauthorizedBehavior = "returnNull" | "throw" | "redirectToProcore";

export function getQueryFn<T>(_options?: {
  on401?: UnauthorizedBehavior;
}): QueryFunction<T> {
  return async ({ queryKey }) => {
    const path = queryKey.join("/") as string;
    return requestJson<T>(path);
  };
}

export { requestJson };

function onQueryOrMutationError(error: unknown): void {
  handleGlobalApiError(error);
}

export const queryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error) => {
      onQueryOrMutationError(error);
    },
  }),
  mutationCache: new MutationCache({
    onError: (error, _variables, _context, mutation) => {
      onQueryOrMutationError(error);
      // Local mutation onError owns the toast when present.
      if (mutation.options.onError) return;
      // PROCORE_NOT_CONNECTED is an empty-state, not a destructive toast.
      if (error instanceof ApiError && error.code === "PROCORE_NOT_CONNECTED") return;
      toast({
        title: "Request failed",
        description: getErrorMessage(error),
        variant: "destructive",
      });
    },
  }),
  defaultOptions: {
    queries: {
      queryFn: getQueryFn(),
      refetchInterval: false,
      refetchOnWindowFocus: false,
      staleTime: Infinity,
      retry: (failureCount, err) =>
        err instanceof ApiError && err.isRetryable && failureCount < 2,
      retryDelay: (attempt) => Math.min(1000 * 2 ** attempt, 8000),
    },
    mutations: {
      retry: false,
    },
  },
});
