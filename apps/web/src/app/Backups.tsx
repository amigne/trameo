/**
 * Backups (ADR 0012): status, list and proof of each backup, start on request. Reserved
 * for administrators.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { components } from "@trameo/api-client";
import { formatSize } from "@trameo/editor";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { Button, cn } from "@trameo/ui";
import { CircleAlert, CircleCheck, Clock, DatabaseBackup, LoaderCircle } from "lucide-react";
import { useState } from "react";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { errorMessage } from "./session.tsx";

type BackupState = components["schemas"]["BackupStateOut"];
type Backup = components["schemas"]["BackupOut"];

const KEY = ["admin", "backups"];
const dateTime = {
  format: (date: Date | number) =>
    dateTimeFormat(currentFormats(), { dateStyle: "medium", timeStyle: "short" }).format(date),
};

/** Status of the backups; read again every 3 s while a backup runs or is requested. */

// Names of the proof's checks, as the server writes them (ADR 0012).
const CHECKS: Record<string, () => string> = {
  manifest: () => t("manifest"),
  dump: () => t("dump"),
  "attached files": () => t("attached files"),
  restore: () => t("restore"),
  schema: () => t("schema"),
  counts: () => t("counts"),
  documents: () => t("documents"),
};

const CHANNELS: Record<string, () => string> = {
  webhook: () => t("webhook"),
  email: () => t("email"),
};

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

/** Size of a backup, in the reader's language and separators. */
const size = formatSize;

/** Readable scheduled time for simple crons ("30 3 * * *"); otherwise the cron as is. */
function schedule(cron: string): string {
  const match = /^(\d{1,2}) (\d{1,2}) \* \* \*$/.exec(cron.trim());
  if (!match) return t("on “{{cron}}” (UTC)", { cron });
  return t("every day at {{hour}}:{{minute}} (UTC)", {
    hour: match[2],
    minute: match[1]?.padStart(2, "0"),
  });
}

const statusLabel: Record<Backup["status"], string> = {
  get ok() {
    return t("Proven");
  },
  get failed() {
    return t("Failed");
  },
  get running() {
    return t("Running");
  },
  get unverified() {
    return t("Not proven");
  },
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
  // Time of the request: follow the status until a more recent backup finishes.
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
  if (!data) return <p className="text-fg-faint">{t("Loading…")}</p>;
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
            {t(
              "Backup {{schedule}}, restored at once into a throwaway database to prove it. {{keep}} proven backups kept.",
              { schedule: schedule(data.config.cron), keep: data.config.keep },
            )}
          </p>
          <p className="text-[12px] text-fg-muted">
            {alerts.length
              ? t("Alerts by {{channels}} if a backup fails or is older than {{hours}} h.", {
                  channels: alerts
                    .map((channel) => CHANNELS[channel]?.() ?? channel)
                    .join(t(" and ")),
                  hours: data.config.max_age_hours,
                })
              : t(
                  "No alert set up: define TRAMEO_ALERT_WEBHOOK_URL or TRAMEO_ALERT_EMAIL (see the guide).",
                )}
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
          {data.running ? t("Backing up…") : t("Back up now")}
        </Button>
        <span id="backup-hint" className="text-[12px] text-fg-faint">
          {requested && !data.running ? t("Requested: the worker takes it…") : ""}
        </span>
      </div>
      {error && <p className="text-danger">{error}</p>}
      {data.backups.length > 0 ? (
        <ul className="flex flex-col divide-y divide-border" aria-label={t("Backups")}>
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
                      {backup.kind === "manual" ? t(" · on demand") : ""}
                    </span>
                    <span className="block truncate text-[12px] text-fg-faint">
                      {statusLabel[backup.status]}
                      {backup.pages !== null
                        ? t(" · {{count}} pages", { count: backup.pages })
                        : ""}
                      {t(" · {{count}} attached files · {{size}}", {
                        count: backup.files,
                        size: size(backup.size),
                      })}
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
                              <span className="font-medium">
                                {CHECKS[check.name]?.() ?? check.name}
                              </span>
                              {t(": ")}
                              {check.detail}
                            </span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      !backup.error && <p className="text-fg-faint">{t("Not proven yet.")}</p>
                    )}
                    <p className="text-fg-faint">
                      {t("Name:")} <code>{backup.name}</code>
                      {backup.verified_at
                        ? t(" · proven on {{date}}", {
                            date: dateTime.format(new Date(backup.verified_at)),
                          })
                        : ""}
                    </p>
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-fg-faint">{t("No backup yet.")}</p>
      )}
    </div>
  );
}

/** Warning for administrators when the backup is not in a good state. */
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
        {status === "failed" ? t("Backup failing") : t("Backup late")}
      </span>
    </button>
  );
}
