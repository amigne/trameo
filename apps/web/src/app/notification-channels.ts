/**
 * Apprise addresses of notification channels (#221): the ntfy helper builds one from a
 * server, a topic and an optional access token.
 */

export interface NtfyFields {
  server: string;
  topic: string;
  token: string;
}

export const NTFY_DEFAULT_SERVER = "https://ntfy.sh";

/** The Apprise URL of a ntfy topic, or null while a field is missing or invalid. */
export function ntfyUrl({ server, topic, token }: NtfyFields): string | null {
  const name = topic.trim().replace(/^\/+|\/+$/g, "");
  if (!name || !/^[\w-]{1,64}$/.test(name)) return null;
  let parsed: URL;
  try {
    parsed = new URL(server.trim() || NTFY_DEFAULT_SERVER);
  } catch {
    return null;
  }
  if (parsed.protocol !== "https:" && parsed.protocol !== "http:") return null;
  const scheme = parsed.protocol === "https:" ? "ntfys" : "ntfy";
  const secret = token.trim();
  const auth = secret ? `${encodeURIComponent(secret)}@` : "";
  const path = parsed.pathname.replace(/\/+$/, "");
  return `${scheme}://${auth}${parsed.host}${path}/${name}`;
}

/** Whether a server is ntfy.sh, where anyone who knows the topic reads it. */
export function isPublicNtfy(server: string): boolean {
  try {
    return new URL(server.trim() || NTFY_DEFAULT_SERVER).hostname === "ntfy.sh";
  } catch {
    return false;
  }
}
