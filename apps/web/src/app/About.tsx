/** About window (#151): the version of Trameo and what identifies this build. */

import { Dialog } from "@trameo/ui";
import { useInstance } from "./api.ts";
import { build, buildDetail } from "./build-info.ts";
import { t } from "./i18n.ts";

export function AboutDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const instance = useInstance();
  const detail = buildDetail(build);
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title={t("About Trameo")}>
      <dl className="grid grid-cols-[auto_1fr] gap-x-6 gap-y-2">
        <dt className="text-fg-muted">{t("Version")}</dt>
        <dd className="font-medium">{instance.data?.version ?? "…"}</dd>
        {detail?.kind === "commit" && (
          <>
            <dt className="text-fg-muted">{t("Commit")}</dt>
            <dd className="font-mono text-[12px]" title={build.commit}>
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
    </Dialog>
  );
}
