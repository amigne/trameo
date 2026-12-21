/**
 * What the e2e scenarios share (#572): the server, the administrator account, the log,
 * the checks, the sign-in and the copy of its cookies into a browser.
 *
 *   TRAMEO_URL=http://localhost:8080 TRAMEO_ADMIN_EMAIL=… TRAMEO_ADMIN_PASSWORD=… \
 *     node scripts/e2e/<scenario>.mjs
 */
import { request } from "playwright-core";

export const BASE = process.env.TRAMEO_URL ?? "http://localhost:8080";
export const ADMIN = {
  email: process.env.TRAMEO_ADMIN_EMAIL,
  password: process.env.TRAMEO_ADMIN_PASSWORD,
};
if (!ADMIN.email || !ADMIN.password) throw new Error("TRAMEO_ADMIN_EMAIL/PASSWORD missing");

export const log = (...args) => console.log(new Date().toISOString().slice(11, 23), ...args);

export function check(condition, what) {
  if (!condition) throw new Error(`failed: ${what}`);
  log("ok:", what);
}

/** The JSON of a successful answer (null for 204); any other status stops the scenario. */
export async function ok(response, what) {
  if (!response.ok()) throw new Error(`${what}: ${response.status()} ${await response.text()}`);
  return response.status() === 204 ? null : response.json();
}

/** An API client signed in with `account` (the administrator by default). */
export async function signIn(account = ADMIN) {
  const api = await request.newContext({ baseURL: BASE });
  await ok(await api.post("/api/v1/auth/login", { data: account }), "sign-in");
  return api;
}

/** Signs a browser context in with the session of an API client. */
export async function shareCookies(api, context) {
  const { cookies } = await api.storageState();
  await context.addCookies(cookies.map((cookie) => ({ ...cookie, secure: false })));
}
