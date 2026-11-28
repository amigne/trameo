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

export type ConnectionState = "online" | "offline" | "checking";

/** État de la connexion au serveur, d'après `/readyz`. */
export function useServerStatus(): ConnectionState {
  const query = useQuery({
    queryKey: ["readyz"],
    queryFn: async () => {
      const { response } = await api.GET("/readyz");
      return response.ok;
    },
    refetchInterval: 15_000,
    retry: false,
  });
  if (query.isPending) return "checking";
  return query.data ? "online" : "offline";
}
