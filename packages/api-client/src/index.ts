import createClient from "openapi-fetch";
import type { components, paths } from "./schema.ts";

export type { components, paths };
export type Schemas = components["schemas"];

/** Client typé de l'API Trameo, généré depuis la spécification OpenAPI du serveur. */
export function createApiClient(baseUrl = "") {
  return createClient<paths>({ baseUrl, credentials: "include" });
}

export type ApiClient = ReturnType<typeof createApiClient>;
