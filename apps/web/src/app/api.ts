import { useQuery } from "@tanstack/react-query";
import { createApiClient } from "@trameo/api-client";
import { finishSignOut } from "./pending-logout.ts";

export const api = createApiClient();
// Signing in included: it would otherwise be undone by the sign-out that waits.
api.use({
  async onRequest() {
    await finishSignOut();
    return undefined;
  },
});

/**
 * The result of a request whose failure on the network is an error of the request, like a
 * refusal of the server, instead of an exception: for a window that must show a message and
 * give its buttons back (#964).
 */
export async function answered<T extends object>(
  request: Promise<T>,
): Promise<T | { data?: undefined; error: { code: "unreachable" }; response?: undefined }> {
  try {
    return await request;
  } catch (error) {
    console.warn("no answer from the server", error);
    return { error: { code: "unreachable" } };
  }
}

export function useInstance() {
  return useQuery({
    queryKey: ["instance"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/instance");
      if (error || !data) throw new Error("instance unavailable");
      return data;
    },
  });
}
