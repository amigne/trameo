/**
 * What the native clients leave to a browser (#352, ADR 0037): the administration of the
 * instance and the security pages of an account refuse the device's token. Instead of an
 * error, the application says so and links to the same page on the server, opened in the
 * person's browser (links to other sites leave the application, ADR 0041).
 */
import { Dialog } from "@trameo/ui";
import { ExternalLink } from "lucide-react";
import { useAppT } from "./i18n.ts";
import { nativeServer } from "./native.ts";

/** A window of settings that a link can open: `?settings=admin` or `?settings=account&tab=…`. */
export type SettingsLink = { dialog: "account" | "admin"; tab?: string | undefined };

/** The page of the server that opens these settings, or null outside the application. */
export function settingsUrl(link: SettingsLink): string | null {
  const server = nativeServer();
  if (!server) return null;
  const url = new URL("/", server);
  url.searchParams.set("settings", link.dialog);
  if (link.tab) url.searchParams.set("tab", link.tab);
  return url.toString();
}

/**
 * The settings asked by the address, taken out of it (once, at start): a reload or a shared
 * address does not open them again.
 */
export function takeSettingsLink(): SettingsLink | null {
  if (typeof window === "undefined") return null;
  const params = new URLSearchParams(location.search);
  const dialog = params.get("settings");
  if (dialog !== "account" && dialog !== "admin") return null;
  const tab = params.get("tab") ?? undefined;
  params.delete("settings");
  params.delete("tab");
  const rest = params.toString();
  history.replaceState(history.state, "", `${location.pathname}${rest ? `?${rest}` : ""}`);
  return { dialog, tab };
}

/** The explanation and the link to the browser. */
export function BrowserOnly({ link, text }: { link: SettingsLink; text: string }) {
  const t = useAppT();
  const url = settingsUrl(link);
  return (
    <div className="flex flex-col items-start gap-3">
      <p className="text-fg-muted">{text}</p>
      {url && (
        <>
          <a
            href={url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex h-8 items-center gap-1.5 rounded-md bg-accent px-3 text-sm text-accent-fg hover:bg-accent-hover"
          >
            <ExternalLink aria-hidden className="size-3.5" />
            {t("Open in the browser")}
          </a>
          <p className="break-all text-[12px] text-fg-faint">{url}</p>
        </>
      )}
    </div>
  );
}

/** In the application, "Administration" opens this window instead. */
export function AdminInBrowserDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useAppT();
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("Administration")}>
      <BrowserOnly
        link={{ dialog: "admin" }}
        text={t(
          "The administration of the instance is done in a browser only. Open Trameo in your browser to go on.",
        )}
      />
    </Dialog>
  );
}

/** A tab of "My account" that only a browser can show. */
export function AccountInBrowser({ tab }: { tab: string }) {
  const t = useAppT();
  return (
    <BrowserOnly
      link={{ dialog: "account", tab }}
      text={t(
        "For your security, this is done in a browser only. Open Trameo in your browser to go on.",
      )}
    />
  );
}
