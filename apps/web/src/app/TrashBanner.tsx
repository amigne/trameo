import { Button } from "@trameo/ui";
import { RotateCcw } from "lucide-react";
import { useState } from "react";
import { t } from "./i18n.ts";
import { useWorkspace } from "./workspace.tsx";

export function TrashBanner({
  id,
  onRestore,
  onPurge,
  what = t("This page"),
}: {
  /** The item: an empty one about to be erased (#435) offers Undo only. */
  id: string;
  onRestore: () => void;
  onPurge: () => void;
  what?: string;
}) {
  const [confirming, setConfirming] = useState(false);
  const erasing = useWorkspace().tree.get(id)?.erasing === true;
  if (erasing) {
    return (
      <div
        role="alert"
        className="flex flex-wrap items-center justify-center print:hidden gap-x-3 gap-y-2 border-y border-danger/30 bg-danger/10 px-4 py-2 text-[13px]"
      >
        <span>{t("{{what}} is deleted for good.", { what })}</span>
        <Button size="sm" onClick={onRestore}>
          <RotateCcw className="size-3.5" />
          {t("Undo")}
        </Button>
      </div>
    );
  }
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
