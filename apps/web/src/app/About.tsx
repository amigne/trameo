/** About window (#151): the version of Trameo and what identifies this build. */

import { useQuery } from "@tanstack/react-query";
import { Dialog } from "@trameo/ui";
import { useState } from "react";
import { api } from "./api.ts";
import { buildDetail } from "./build-info.ts";
import { confetti, FIRST_RELEASE_DAY, useRepeatedClicks } from "./flourish.tsx";
import { t } from "./i18n.ts";
import { journalTitle } from "./journal.tsx";

export function AboutDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  // Asked again here: the version, the build and the releases are given to signed-in
  // accounts only (#210, #236), and the instance may have been read before signing in.
  const instance = useQuery({
    queryKey: ["instance", "signed-in"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/instance");
      if (error || !data) throw new Error("instance unavailable");
      return data;
    },
    enabled: open,
  });
  const build = instance.data?.build ?? null;
  const releases = instance.data?.releases ?? [];
  const detail = build ? buildDetail(build) : null;
  const [history, setHistory] = useState(false);
  const onVersionClick = useRepeatedClicks(() => {
    setHistory(true);
    confetti();
  });
  const version = instance.data?.version;
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("About Trameo")}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
        <dt className="text-fg-muted">{t("Version")}</dt>
        {/* biome-ignore lint/a11y/useKeyWithClickEvents: a pointer-only touch, nothing to reach by keyboard. */}
        <dd className="font-medium select-none" onClick={onVersionClick}>
          {version ?? "…"}
        </dd>
        {detail?.kind === "commit" && (
          <>
            <dt className="text-fg-muted">{t("Commit")}</dt>
            <dd className="font-mono text-[12px]" title={build?.commit}>
              {detail.value}
            </dd>
          </>
        )}
        {detail?.kind === "date" && (
          <>
            <dt className="text-fg-muted">{t("Build date")}</dt>
            <dd>{detail.value}</dd>
          </>
        )}
        <dt className="text-fg-muted">{t("License")}</dt>
        <dd>BSD 3-Clause</dd>
      </dl>
      {history && (
        <section className="mt-5 border-t border-border pt-4" aria-label={t("Release history")}>
          <h3 className="mb-2 text-[12px] font-semibold tracking-wide text-fg-faint uppercase">
            {t("Release history")}
          </h3>
          {/* About seven lines, the latest first; the older ones further down. */}
          <ol className="flex max-h-[10.5rem] flex-col gap-1 overflow-y-auto pr-2">
            {version && !releases.some((release) => version.startsWith(release.version)) && (
              <li className="flex shrink-0 justify-between gap-4">
                <span className="font-medium">v{version}</span>
                <span className="text-fg-muted">{t("Being woven")}</span>
              </li>
            )}
            {[...releases].reverse().map((release) => (
              <li key={release.version} className="flex shrink-0 justify-between gap-4">
                <span className="font-medium">v{release.version}</span>
                <span className="text-fg-muted">{journalTitle(release.day)}</span>
              </li>
            ))}
          </ol>
          <p className="mt-3 text-[12px] text-fg-faint">
            {t("Woven thread by thread since {{day}}.", { day: journalTitle(FIRST_RELEASE_DAY) })}
          </p>
        </section>
      )}
    </Dialog>
  );
}
