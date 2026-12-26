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
