/** What the two import windows share (#569): sending, following and reporting a job. */
import type { Schemas } from "@trameo/api-client";
import { Button, cn } from "@trameo/ui";
import { CheckCircle2, TriangleAlert } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";
import { api } from "./api.ts";
import { serverMessage } from "./errors.ts";
import { t } from "./i18n.ts";
import { errorMessage } from "./session.tsx";
import type { Uploaded } from "./upload.ts";

export type ImportJob = Schemas["ImportOut"];

export const PHASES: Record<string, string> = {
  get reading() {
    return t("Reading the archive");
  },
  get files() {
    return t("Sending attachments");
  },
  get pages() {
    return t("Writing pages");
  },
  get tree() {
    return t("Adding to the tree");
  },
};

/** The job the server started for an archive sent, or an error that says why not. */
export async function startedJob(
  upload: Promise<Uploaded>,
  forbidden?: string,
): Promise<ImportJob> {
  const answer = await upload.catch(() => {
    throw new Error(t("Upload interrupted: check the connection to the server."));
  });
  if (answer.status === 202) return JSON.parse(answer.text) as ImportJob;
  if (answer.status === 403 && forbidden) throw new Error(forbidden);
  const fallback =
    answer.status === 413
      ? t("Archive too large for this server.")
      : t("The server refused the archive ({{status}}).", { status: answer.status });
  let body: unknown = null;
  try {
    body = JSON.parse(answer.text);
  } catch {
    // not JSON: the fallback says the status
  }
  throw new Error(errorMessage(body, fallback));
}

/** Reads the job `jobId` again every second while it is `running`. */
export function useJobProgress(
  jobId: string | null,
  running: boolean,
  onJob: (job: ImportJob) => void,
): void {
  const latest = useRef(onJob);
  latest.current = onJob;
  useEffect(() => {
    if (!jobId || !running) return;
    let active = true;
    const timer = window.setInterval(async () => {
      const { data } = await api.GET("/api/v1/imports/{import_id}", {
        params: { path: { import_id: jobId } },
      });
      if (active && data) latest.current(data);
    }, 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [jobId, running]);
}

export function Progress({ label, ratio }: { label: string; ratio: number | null }) {
  return (
    <div className="flex flex-col gap-2 py-2" aria-live="polite">
      <div className="flex justify-between text-fg-muted">
        <span>{label}</span>
        {ratio !== null && <span>{Math.round(ratio * 100)} %</span>}
      </div>
      <div
        className="h-1.5 overflow-hidden rounded-full bg-bg-hover"
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={ratio === null ? undefined : Math.round(ratio * 100)}
      >
        <div
          className={cn(
            "h-full rounded-full bg-accent transition-[width]",
            ratio === null && "w-1/3 animate-pulse",
          )}
          style={ratio === null ? undefined : { width: `${Math.max(2, ratio * 100)}%` }}
        />
      </div>
      <p className="text-fg-faint">
        {t("The import goes on on the server if you close this window.")}
      </p>
    </div>
  );
}

/** A job that failed: its error and a button to start again. */
export function JobFailed({ job, onAgain }: { job: ImportJob; onAgain: () => void }) {
  return (
    <div className="flex flex-col gap-3">
      <p role="alert" className="flex items-start gap-2 text-danger">
        <TriangleAlert className="mt-0.5 size-4 shrink-0" />
        {serverMessage(job.error_code, job.error_params, job.error) ?? t("The import failed.")}
      </p>
      <div className="flex justify-end">
        <Button onClick={onAgain}>{t("Start again")}</Button>
      </div>
    </div>
  );
}

export interface JobReport {
  pages?: number;
  databases?: number;
  folders?: number;
  files?: number;
  warnings?: string[];
}

/**
 * The report of a job done: what was created (`more` adds lines to the list), `notes`
 * below it, then the warnings and the `actions`.
 */
export function JobDone({
  report,
  more,
  notes,
  actions,
}: {
  report: JobReport;
  more?: ReactNode;
  notes?: ReactNode;
  actions: ReactNode;
}) {
  const warnings = report.warnings ?? [];
  return (
    <div className="flex flex-col gap-3">
      <p className="flex items-center gap-2 font-medium text-fg">
        <CheckCircle2 className="size-4 text-success" />
        {t("Import done")}
      </p>
      <ul className="list-disc pl-5 text-fg-muted">
        <li>{t("{{count}} pages", { count: report.pages ?? 0 })}</li>
        <li>{t("{{count}} folders", { count: report.folders ?? 0 })}</li>
        {(report.databases ?? 0) > 0 && (
          <li>{t("{{count}} databases", { count: report.databases ?? 0 })}</li>
        )}
        <li>{t("{{count}} attached files", { count: report.files ?? 0 })}</li>
        {more}
      </ul>
      {notes}
      {warnings.length > 0 && (
        <details className="rounded-md border border-border bg-bg-subtle px-3 py-2">
          <summary className="cursor-pointer font-medium text-fg">
            {t("{{count}} warnings", { count: warnings.length })}
          </summary>
          <ul className="mt-2 max-h-48 list-disc overflow-y-auto pl-5 text-fg-muted">
            {warnings.map((warning, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: fixed list, never reordered.
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </details>
      )}
      <div className="flex justify-end gap-2">{actions}</div>
    </div>
  );
}
