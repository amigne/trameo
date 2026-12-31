/**
 * Exports prepared by the worker and downloadable for a day: the whole workspace as a zip of
 * `.md` files and attached files (#12, ADR 0029), as a Trameo archive that moves it to another
 * Trameo server (#11, ADR 0034), or as a zip of HTML files (#101, ADR 0064), which a page or a
 * folder has too.
 */
import type { Schemas } from "@trameo/api-client";
import { formatSize } from "@trameo/editor";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { Button, cn, Dialog } from "@trameo/ui";
import { CheckCircle2, Download, FileArchive, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { answered, api } from "./api.ts";
import { serverMessage } from "./errors.ts";
import { t } from "./i18n.ts";
import { errorMessage } from "./session.tsx";

type ExportJob = Schemas["ExportOut"];
type ExportFormat = ExportJob["format"];

type Stage =
  | { kind: "loading" }
  | { kind: "idle" }
  | { kind: "job"; job: ExportJob }
  | { kind: "error"; message: string };

function waiting(job: ExportJob): boolean {
  return job.status === "pending" || job.status === "running";
}

export interface ExportedPage {
  id: string;
  title: string;
  /** Whether it can be exported alone, or with what is under it. */
  choice: boolean;
}

const TITLES: Record<ExportFormat, () => string> = {
  markdown: () => t("Export as Markdown"),
  trameo: () => t("Export as a Trameo archive"),
  html: () => t("Export as HTML"),
};

function about(format: ExportFormat): string {
  if (format === "trameo")
    return t(
      "A .trameo file with everything in the workspace: pages, folders, databases, tags, properties, collections, templates, comments, the trash and the attached files. Another Trameo server imports it as a new workspace, without losing anything.",
    );
  if (format === "html")
    return t(
      "A .zip of pages that any browser opens, without Trameo and without a network: attached files beside them, links between pages kept. Anyone who gets the file can read them.",
    );
  return t(
    "A .zip of the whole workspace: folders and pages as Markdown files (a page with subpages also gets a folder), attached files beside them, links between pages kept. Title, tags, icon, dates and properties are in each file's YAML header. Obsidian opens it as a vault, and Trameo can import it again.",
  );
}

export function ExportDialog({
  workspaceId,
  workspaceName,
  format = "markdown",
  page = null,
  open,
  onOpenChange,
}: {
  workspaceId: string;
  workspaceName: string;
  format?: ExportFormat;
  /** The page, folder or database exported as HTML, instead of the whole workspace. */
  page?: ExportedPage | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [stage, setStage] = useState<Stage>({ kind: "loading" });
  const jobId = stage.kind === "job" ? stage.job.id : null;
  const running = stage.kind === "job" && waiting(stage.job);
  const [subpages, setSubpages] = useState(true);
  const pageId = page?.id ?? null;

  // On opening: the latest export still waiting or downloadable, if any.
  useEffect(() => {
    if (!open) return;
    let active = true;
    setStage({ kind: "loading" });
    const recent = pageId
      ? answered(
          api.GET("/api/v1/pages/{page_id}/exports", { params: { path: { page_id: pageId } } }),
        )
      : answered(
          api.GET("/api/v1/workspaces/{workspace_id}/exports", {
            params: { path: { workspace_id: workspaceId }, query: { format } },
          }),
        );
    void recent.then(({ data, error }) => {
      if (!active) return;
      if (error) {
        setStage({ kind: "error", message: errorMessage(error) });
        return;
      }
      // An export of a page takes a moment, and the page may have changed: only one being
      // made is shown again.
      const latest = data?.find((job) => !pageId || waiting(job));
      setStage(
        latest && (waiting(latest) || latest.status === "done")
          ? { kind: "job", job: latest }
          : { kind: "idle" },
      );
    });
    return () => {
      active = false;
    };
  }, [open, workspaceId, format, pageId]);

  // Progress: the status is read again every second until the archive is ready.
  useEffect(() => {
    if (!jobId || !running) return;
    let active = true;
    const timer = window.setInterval(async () => {
      const { data } = await api.GET("/api/v1/exports/{export_id}", {
        params: { path: { export_id: jobId } },
      });
      if (active && data) setStage({ kind: "job", job: data });
    }, 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [jobId, running]);

  async function start() {
    const { data, error } = pageId
      ? await answered(
          api.POST("/api/v1/pages/{page_id}/exports", {
            params: { path: { page_id: pageId }, query: { subpages: subpages || !page?.choice } },
          }),
        )
      : await answered(
          api.POST("/api/v1/workspaces/{workspace_id}/exports", {
            params: { path: { workspace_id: workspaceId }, query: { format } },
          }),
        );
    if (data) setStage({ kind: "job", job: data });
    else setStage({ kind: "error", message: errorMessage(error, t("The export failed.")) });
  }

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={TITLES[format]()}
      description={page?.title ?? workspaceName}
    >
      <div className="flex flex-col gap-4 text-sm">
        <p className="text-fg-muted">{about(format)}</p>
        {stage.kind === "loading" ? null : stage.kind === "job" ? (
          <JobView job={stage.job} onAgain={start} />
        ) : (
          <>
            {page?.choice && (
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={subpages}
                  onChange={(event) => setSubpages(event.target.checked)}
                />
                {t("With its subpages")}
              </label>
            )}
            {stage.kind === "error" && (
              <p role="alert" className="text-danger">
                {stage.message}
              </p>
            )}
            <div className="flex justify-end gap-2">
              <Button variant="ghost" onClick={() => onOpenChange(false)}>
                {t("Cancel")}
              </Button>
              <Button onClick={start}>
                <FileArchive className="size-3.5" />
                {t("Prepare the export")}
              </Button>
            </div>
          </>
        )}
      </div>
    </Dialog>
  );
}

function JobView({ job, onAgain }: { job: ExportJob; onAgain: () => void }) {
  if (waiting(job)) {
    const ratio = job.total > 0 ? job.done / job.total : null;
    const label =
      job.status === "pending"
        ? t("Waiting for the server")
        : job.total > 0
          ? t("Writing pages ({{done}} of {{total}})", { done: job.done, total: job.total })
          : t("Preparing the archive");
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
          {t("The export goes on on the server if you close this window.")}
        </p>
      </div>
    );
  }
  if (job.status !== "done") {
    return (
      <div className="flex flex-col gap-3">
        <p role="alert" className="flex items-start gap-2 text-danger">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          {serverMessage(job.error_code, null, job.error) ?? t("The export failed.")}
        </p>
        <div className="flex justify-end">
          <Button onClick={onAgain}>{t("Start again")}</Button>
        </div>
      </div>
    );
  }
  const report = job.report as {
    pages?: number;
    databases?: number;
    folders?: number;
    files?: number;
    missing_files?: number;
  };
  const expires = job.expires_at ? new Date(job.expires_at) : null;
  return (
    <div className="flex flex-col gap-3">
      <p className="flex items-center gap-2 font-medium text-fg">
        <CheckCircle2 className="size-4 text-success" />
        {t("Export ready")}
        <span className="font-normal text-fg-faint">{formatSize(job.size)}</span>
      </p>
      <ul className="list-disc pl-5 text-fg-muted">
        <li>{t("{{count}} pages", { count: report.pages ?? 0 })}</li>
        <li>{t("{{count}} folders", { count: report.folders ?? 0 })}</li>
        {(report.databases ?? 0) > 0 && (
          <li>{t("{{count}} databases", { count: report.databases ?? 0 })}</li>
        )}
        <li>{t("{{count}} attached files", { count: report.files ?? 0 })}</li>
        {(report.missing_files ?? 0) > 0 && (
          <li>
            {t(
              "{{count}} files left out: not yet sent to the server by the device they were added on",
              { count: report.missing_files ?? 0 },
            )}
          </li>
        )}
      </ul>
      {expires && (
        <p className="text-fg-faint">
          {t("Available until {{date}}.", {
            date: dateTimeFormat(currentFormats(), {
              dateStyle: "medium",
              timeStyle: "short",
            }).format(expires),
          })}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onAgain}>
          {t("Export again")}
        </Button>
        <Button
          variant="primary"
          onClick={() => window.location.assign(`/api/v1/exports/${job.id}/archive`)}
        >
          <Download className="size-3.5" />
          {t("Download")}
        </Button>
      </div>
    </div>
  );
}
