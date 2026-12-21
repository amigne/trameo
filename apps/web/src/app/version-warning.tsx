/**
 * The native clients and their server must run the same version of Trameo until 1.0.0
 * (#353): the application ships its own web app, which a server of another version may not
 * answer as it expects. The application says so, at each start, instead of failing later.
 */
import { useQuery } from "@tanstack/react-query";
import { TriangleAlert, X } from "lucide-react";
import { useState } from "react";
import { api } from "./api.ts";
import { useAppT } from "./i18n.ts";
import { native } from "./native.ts";

/** The version of the application around the page, if any (set by the application). */
export function appVersion(): string | null {
  return native?.version ?? null;
}

// 1.2.3, then a pre-release (`-rc.1` as npm writes it, `rc1` as Python does) and build data.
const VERSION =
  /^v?(\d+(?:\.\d+)*)(?:[-_.]?(a|alpha|b|beta|c|rc|pre|preview|dev)[-_.]?(\d*))?(?:\+.*)?$/;
const STAGES: Record<string, string> = {
  a: "a",
  alpha: "a",
  b: "b",
  beta: "b",
  c: "rc",
  rc: "rc",
  pre: "rc",
  preview: "rc",
  dev: "dev",
};

/** One spelling for both ecosystems (#557): `0.3.5-rc.1` (app) and `0.3.5rc1` (server). */
export function normalVersion(version: string): string {
  const text = version.trim().toLowerCase();
  const match = VERSION.exec(text);
  if (!match) return text;
  const [, release, stage, number] = match;
  if (!stage) return release ?? text;
  return `${release}${STAGES[stage] ?? stage}${number || "0"}`;
}

/** True when both versions are known and differ. */
export function versionsDiffer(app: string | null, server: string | null | undefined): boolean {
  return !!app && !!server && normalVersion(app) !== normalVersion(server);
}

/** A bar above the page while the application and its server differ; closed until the next start. */
export function VersionWarning() {
  const t = useAppT();
  const app = appVersion();
  const [closed, setClosed] = useState(false);
  // The server gives its version to signed-in accounts only (#210): asked here, signed in.
  const instance = useQuery({
    queryKey: ["instance", "signed-in"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/instance");
      if (error || !data) throw new Error("instance unavailable");
      return data;
    },
    enabled: app !== null,
  });
  const server = instance.data?.version;
  if (closed || !server || !versionsDiffer(app, server)) return null;
  return (
    <div
      role="alert"
      className="flex items-start gap-2 border-b border-border bg-warning/10 px-3 py-2 text-[13px] text-fg print:hidden"
    >
      <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-warning" />
      <p className="min-w-0 flex-1">
        {t(
          "This server runs Trameo {{server}}, this application is {{app}}. Install the application of the same version as the server: some features may not work.",
          { server, app },
        )}
      </p>
      <button
        type="button"
        aria-label={t("Close")}
        className="grid size-6 shrink-0 place-items-center rounded-md text-fg-muted hover:bg-bg-hover hover:text-fg"
        onClick={() => setClosed(true)}
      >
        <X className="size-3.5" />
      </button>
    </div>
  );
}
