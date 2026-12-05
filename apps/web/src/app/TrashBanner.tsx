import { Button } from "@trameo/ui";
import { RotateCcw } from "lucide-react";
import { useState } from "react";
import { t } from "./i18n.ts";

export function TrashBanner({
  onRestore,
  onPurge,
  what = t("This page"),
}: {
  onRestore: () => void;
  onPurge: () => void;
  what?: string;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center justify-center print:hidden gap-x-3 gap-y-2 border-y border-danger/30 bg-danger/10 px-4 py-2 text-[13px]"
    >
      <span>{t("{{what}} is in the trash.", { what })}</span>
      <Button size="sm" onClick={onRestore}>
        <RotateCcw className="size-3.5" />
        {t("Restore")}
      </Button>
      {confirming ? (
        <>
          <span className="text-fg-muted">{t("Delete for good?")}</span>
          <Button size="sm" className="border-danger text-danger" onClick={onPurge}>
            {t("Yes, delete")}
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
            {t("Cancel")}
          </Button>
        </>
      ) : (
        <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
          {t("Delete for good")}
        </Button>
      )}
    </div>
  );
}
