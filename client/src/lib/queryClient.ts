import { QueryClient, QueryFunction } from "@tanstack/react-query";

import { apiErrorFromResponse, apiFetch, apiRequest as httpApiRequest, requestJson } from "@/lib/api/http";
import { ApiError } from "@/lib/errors";
import { signInThroughProcore } from "@/lib/procore_embed";
import { apiUrl } from "@/lib/api/base_url";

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

type UnauthorizedBehavior = "returnNull" | "throw" | "redirectToProcore";
export const getQueryFn: <T>(options: {
  on401: UnauthorizedBehavior;
}) => QueryFunction<T> =
  ({ on401: unauthorizedBehavior }) =>
  async ({ queryKey }) => {
    const path = queryKey.join("/") as string;
    const res = await apiFetch(path);

    if (!res.ok) {
      const error = await apiErrorFromResponse(res);
      if (res.status === 401 && error.code !== "PROCORE_AUTH_EXPIRED") {
        if (unauthorizedBehavior === "returnNull") {
          return null;
        }
        if (unauthorizedBehavior === "redirectToProcore") {
          void signInThroughProcore(apiUrl("/api/procore/oauth/authorize"));
          throw new ApiError("Redirecting to Procore authentication", {
            status: 401,
            code: "UNAUTHENTICATED",
            requestId: error.requestId,
          });
        }
      }
      throw error;
    }
    try {
      const data = (await res.json()) as T;
      if (data == null) {
        throw new ApiError("The server returned an unreadable response.", {
          status: res.status,
          code: "INVALID_RESPONSE",
          requestId: res.headers.get("x-request-id") ?? undefined,
        });
      }
      return data;
    } catch (cause) {
      if (cause instanceof ApiError) throw cause;
      throw new ApiError("The server returned an unreadable response.", {
        status: res.status,
        code: "INVALID_RESPONSE",
        requestId: res.headers.get("x-request-id") ?? undefined,
      });
    }
  };

export { requestJson };

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      queryFn: getQueryFn({ on401: "throw" }),
      refetchInterval: false,
      refetchOnWindowFocus: false,
      staleTime: Infinity,
      retry: false,
    },
    mutations: {
      retry: false,
    },
  },
});
