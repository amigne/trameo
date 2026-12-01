/**
 * Sauvegardes (ADR 0012) : état, liste et preuve de chaque sauvegarde, lancement à la
 * demande. Réservé aux administrateurs.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { components } from "@trameo/api-client";
import { Button, cn } from "@trameo/ui";
import { CircleAlert, CircleCheck, Clock, DatabaseBackup, LoaderCircle } from "lucide-react";
import { useState } from "react";
import { api } from "./api.ts";
import { errorMessage } from "./session.tsx";

type BackupState = components["schemas"]["BackupStateOut"];
type Backup = components["schemas"]["BackupOut"];

const KEY = ["admin", "backups"];
const dateTime = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });

/** État des sauvegardes ; relu toutes les 3 s tant qu'une sauvegarde tourne ou est demandée. */
export function useBackups(enabled: boolean, waiting = false) {
  return useQuery({
    queryKey: KEY,
    enabled,
    refetchInterval: (query) =>
      waiting || (query.state.data as BackupState | undefined)?.running ? 3000 : false,
    queryFn: async (): Promise<BackupState> => {
      const { data, error } = await api.GET("/api/v1/admin/backups");
      if (error || !data) throw new Error(errorMessage(error));
      return data;
    },
  });
}

function size(bytes: number): string {
  if (bytes < 1e6) return `${Math.max(1, Math.round(bytes / 1e3))} Ko`;
  if (bytes < 1e9) return `${(bytes / 1e6).toFixed(1).replace(".", ",")} Mo`;
  return `${(bytes / 1e9).toFixed(2).replace(".", ",")} Go`;
}

/** Heure planifiée lisible pour les crons simples (« 30 3 * * * ») ; sinon le cron tel quel. */
function schedule(cron: string): string {
  const match = /^(\d{1,2}) (\d{1,2}) \* \* \*$/.exec(cron.trim());
  if (!match) return `selon « ${cron} » (UTC)`;
  return `chaque jour à ${match[2]} h ${match[1]?.padStart(2, "0")} (UTC)`;
}

const statusLabel: Record<Backup["status"], string> = {
  ok: "Prouvée",
  failed: "Échec",
  running: "En cours",
  unverified: "Non prouvée",
};

function StatusIcon({ status }: { status: Backup["status"] }) {
  if (status === "ok") return <CircleCheck className="size-4 text-success" aria-hidden />;
  if (status === "running")
    return <LoaderCircle className="size-4 animate-spin text-fg-muted" aria-hidden />;
  if (status === "failed") return <CircleAlert className="size-4 text-danger" aria-hidden />;
  return <Clock className="size-4 text-fg-faint" aria-hidden />;
}

export function BackupsSection({ open }: { open: boolean }) {
  const queryClient = useQueryClient();
  // Heure de la demande : on suit l'état jusqu'à ce qu'une sauvegarde plus récente finisse.
  const [requestedAt, setRequestedAt] = useState<number | null>(null);
  const state = useBackups(open, requestedAt !== null);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const start = useMutation({
    mutationFn: async () => {
      const { error } = await api.POST("/api/v1/admin/backups");
      if (error) throw new Error(errorMessage(error));
    },
    onSuccess: () => {
      setError(null);
      setRequestedAt(Date.now() - 5_000);
      void queryClient.invalidateQueries({ queryKey: KEY });
    },
    onError: (e) => setError(e.message),
  });

  const data = state.data;
  const finished = data?.backups.some(
    (b) =>
      requestedAt !== null &&
      new Date(b.created_at).getTime() >= requestedAt &&
      (b.status === "ok" || b.status === "failed"),
  );
  if (finished && requestedAt !== null) setRequestedAt(null);
  const requested = requestedAt !== null && !finished;
  if (state.isError) return <p className="text-danger">{state.error.message}</p>;
  if (!data) return <p className="text-fg-faint">Chargement…</p>;
  const busy = data.running || start.isPending;
  const alerts = data.config.alerts;

  return (
    <div className="flex flex-col gap-3">
      <div
        role="status"
        data-backup-status={data.status}
        className={cn(
          "flex items-start gap-2 rounded-lg p-3",
          data.status === "ok" && "bg-success/10",
          data.status === "never" && "bg-bg-subtle",
          (data.status === "failed" || data.status === "stale") && "bg-danger/10",
        )}
      >
        {data.status === "ok" ? (
          <CircleCheck className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />
        ) : data.status === "never" ? (
          <Clock className="mt-0.5 size-4 shrink-0 text-fg-muted" aria-hidden />
        ) : (
          <CircleAlert className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden />
        )}
        <div className="flex min-w-0 flex-col gap-0.5">
          <p className="font-medium">{data.message}</p>
          <p className="text-[12px] text-fg-muted">
            Sauvegarde {schedule(data.config.cron)}, restaurée aussitôt dans une base jetable pour
            la prouver. {data.config.keep} sauvegardes prouvées gardées.
          </p>
          <p className="text-[12px] text-fg-muted">
            {alerts.length
              ? `Alertes par ${alerts.join(" et ")} si une sauvegarde échoue ou a plus de ${data.config.max_age_hours} h.`
              : "Aucune alerte configurée : définissez TRAMEO_ALERT_WEBHOOK_URL ou TRAMEO_ALERT_EMAIL (voir le guide)."}
          </p>
        </div>
      </div>
      <div className="flex items-center gap-2">
        <Button
          variant="primary"
          onClick={() => start.mutate()}
          disabled={busy}
          aria-describedby="backup-hint"
        >
          {busy ? (
            <LoaderCircle className="size-4 animate-spin" aria-hidden />
          ) : (
            <DatabaseBackup className="size-4" aria-hidden />
          )}
          {data.running ? "Sauvegarde en cours…" : "Sauvegarder maintenant"}
        </Button>
        <span id="backup-hint" className="text-[12px] text-fg-faint">
          {requested && !data.running ? "Demandée : le worker la prend en charge…" : ""}
        </span>
      </div>
      {error && <p className="text-danger">{error}</p>}
      {data.backups.length > 0 ? (
        <ul className="flex flex-col divide-y divide-border" aria-label="Sauvegardes">
          {data.backups.map((backup) => {
            const isOpen = expanded === backup.name;
            return (
              <li key={backup.name} className="py-1.5" data-backup={backup.name}>
                <button
                  type="button"
                  className="flex w-full items-center gap-2 rounded-md text-left hover:bg-bg-hover"
                  aria-expanded={isOpen}
                  onClick={() => setExpanded(isOpen ? null : backup.name)}
                >
                  <StatusIcon status={backup.status} />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate">
                      {dateTime.format(new Date(backup.created_at))}
                      {backup.kind === "manual" ? " · à la demande" : ""}
                    </span>
                    <span className="block truncate text-[12px] text-fg-faint">
                      {statusLabel[backup.status]}
                      {backup.pages !== null ? ` · ${backup.pages} pages` : ""}
                      {` · ${backup.files} fichiers joints · ${size(backup.size)}`}
                    </span>
                  </span>
                </button>
                {isOpen && (
                  <div className="mt-1.5 ml-6 flex flex-col gap-1 text-[12px]">
                    {backup.error && <p className="text-danger">{backup.error}</p>}
                    {backup.checks.length > 0 ? (
                      <ul className="flex flex-col gap-0.5">
                        {backup.checks.map((check) => (
                          <li key={check.name} className="flex gap-1.5">
                            <span className={check.ok ? "text-success" : "text-danger"}>
                              {check.ok ? "✓" : "✗"}
                            </span>
                            <span>
                              <span className="font-medium">{check.name}</span> : {check.detail}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      !backup.error && <p className="text-fg-faint">Preuve pas encore faite.</p>
                    )}
                    <p className="text-fg-faint">
                      Nom : <code>{backup.name}</code>
                      {backup.verified_at
                        ? ` · prouvée le ${dateTime.format(new Date(backup.verified_at))}`
                        : ""}
                    </p>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-fg-faint">Aucune sauvegarde pour l'instant.</p>
      )}
    </div>
  );
}

/** Avertissement pour les administrateurs quand la sauvegarde n'est pas en bon état. */
export function BackupWarning({ onOpen }: { onOpen: () => void }) {
  const state = useBackups(true);
  const status = state.data?.status;
  if (status !== "failed" && status !== "stale") return null;
  return (
    <button
      type="button"
      onClick={onOpen}
      title={state.data?.message}
      className="flex h-7 w-full items-center gap-2 rounded-md bg-danger/10 px-2 text-left text-[13px] text-danger transition-colors hover:bg-danger/15"
    >
      <CircleAlert className="size-4 shrink-0" aria-hidden />
      <span className="truncate">
        {status === "failed" ? "Sauvegarde en échec" : "Sauvegarde en retard"}
      </span>
    </button>
  );
}
