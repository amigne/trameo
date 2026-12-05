import createClient from "openapi-fetch";
import type { components, paths } from "./schema.ts";

export type { components, paths };
export type Schemas = components["schemas"];

/** Typed client of the Trameo API, generated from the server's OpenAPI specification. */
export function createApiClient(baseUrl = "") {
  return createClient<paths>({ baseUrl, credentials: "include" });
}

export type ApiClient = ReturnType<typeof createApiClient>;
