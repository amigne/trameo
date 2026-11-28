import { useQuery } from "@tanstack/react-query";
import { createApiClient } from "@trameo/api-client";

export const api = createApiClient();

export function useInstance() {
  return useQuery({
    queryKey: ["instance"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/instance");
      if (error || !data) throw new Error("instance indisponible");
      return data;
    },
  });
}
