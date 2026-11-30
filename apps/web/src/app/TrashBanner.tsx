import { Button } from "@trameo/ui";
import { RotateCcw } from "lucide-react";
import { useState } from "react";

export function TrashBanner({
  onRestore,
  onPurge,
  what = "Cette page",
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
      <span>{what} est dans la corbeille.</span>
      <Button size="sm" onClick={onRestore}>
        <RotateCcw className="size-3.5" />
        Restaurer
      </Button>
      {confirming ? (
        <>
          <span className="text-fg-muted">Supprimer définitivement ?</span>
          <Button size="sm" className="border-danger text-danger" onClick={onPurge}>
            Oui, supprimer
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
            Annuler
          </Button>
        </>
      ) : (
        <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
          Supprimer définitivement
        </Button>
      )}
    </div>
  );
}
