/**
 * Web Push on this device (#222): the service worker, the browser's subscription, and the
 * channel that sends to it.
 */

const WORKER = "/sw.js";

/** Whether this browser can receive Web Push here (secure page, service workers, push). */
export function pushSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    window.isSecureContext &&
    "serviceWorker" in navigator &&
    "PushManager" in window &&
    "Notification" in window
  );
}

/** Registers the worker when this device already receives push (it shows them). */
export function startPushWorker(): void {
  if (!pushSupported() || Notification.permission !== "granted") return;
  void navigator.serviceWorker.register(WORKER).catch(() => undefined);
}

export function base64UrlToBytes(text: string): Uint8Array<ArrayBuffer> {
  const padded =
    text.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (text.length % 4)) % 4);
  const raw = atob(padded);
  const out = new Uint8Array(new ArrayBuffer(raw.length));
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
  return out;
}

/** The hash the server shows for a channel's endpoint, to recognise this device's channel. */
export async function endpointHash(endpoint: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(endpoint));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0"))
    .join("")
    .slice(0, 32);
}

/** A name for this device, from the browser and the system. */
export function deviceName(agent: string = navigator.userAgent): string {
  const browser = /Edg\//.test(agent)
    ? "Edge"
    : /Firefox\//.test(agent)
      ? "Firefox"
      : /Chrome\//.test(agent)
        ? "Chrome"
        : /Safari\//.test(agent)
          ? "Safari"
          : "Browser";
  const system = /Android/.test(agent)
    ? "Android"
    : /iPhone|iPad/.test(agent)
      ? "iOS"
      : /Windows/.test(agent)
        ? "Windows"
        : /Mac OS X/.test(agent)
          ? "macOS"
          : /Linux/.test(agent)
            ? "Linux"
            : "";
  return system ? `${browser} · ${system}` : browser;
}

export interface PushSubscriptionKeys {
  endpoint: string;
  p256dh: string;
  auth: string;
}

/** The current subscription of this browser, if any. */
export async function currentSubscription(): Promise<PushSubscription | null> {
  if (!pushSupported()) return null;
  const registration = await navigator.serviceWorker.getRegistration(WORKER);
  return (await registration?.pushManager.getSubscription()) ?? null;
}

export type SubscribeResult =
  | { ok: true; keys: PushSubscriptionKeys }
  | { ok: false; reason: "denied" | "failed" };

/** Asks for permission, then subscribes with the server's key. */
export async function subscribe(publicKey: string): Promise<SubscribeResult> {
  const permission = await Notification.requestPermission();
  if (permission !== "granted") return { ok: false, reason: "denied" };
  try {
    const registration = await navigator.serviceWorker.register(WORKER);
    await navigator.serviceWorker.ready;
    const key = base64UrlToBytes(publicKey);
    // Always a new subscription: an earlier one may still be the channel of another
    // account that used this browser (#466), or have another server key.
    await (await registration.pushManager.getSubscription())?.unsubscribe();
    const subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: key,
    });
    const json = subscription.toJSON();
    const p256dh = json.keys?.p256dh;
    const auth = json.keys?.auth;
    if (!json.endpoint || !p256dh || !auth) return { ok: false, reason: "failed" };
    return { ok: true, keys: { endpoint: json.endpoint, p256dh, auth } };
  } catch {
    return { ok: false, reason: "failed" };
  }
}

/**
 * Stops push for the account leaving this browser (#466): removes its channels sending
 * here (`removeChannels`, given this subscription's endpoint hash), then the subscription
 * itself; a channel the server could not remove fails at its next send and is dropped.
 */
export async function forgetPush(
  removeChannels: (hash: string) => Promise<void>,
  subscription: () => Promise<PushSubscription | null> = currentSubscription,
): Promise<void> {
  const current = await subscription().catch(() => null);
  if (!current) return;
  try {
    await removeChannels(await endpointHash(current.endpoint));
  } catch {
    // Offline or signed out already: unsubscribing below is enough.
  }
  await current.unsubscribe().catch(() => false);
}

/** Stops push on this browser. */
export async function unsubscribe(): Promise<void> {
  const subscription = await currentSubscription();
  await subscription?.unsubscribe();
}
