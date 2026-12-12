/**
 * Import of a Trameo archive (#11, ADR 0034): a whole workspace exported from a Trameo
 * server becomes a new shared workspace here, owned by the person importing it.
 */
import type { Schemas } from "@trameo/api-client";
import { formatSize } from "@trameo/editor";
import { Button, Dialog } from "@trameo/ui";
import { ArrowRight, CheckCircle2, FileArchive, TriangleAlert, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, useInstance } from "./api.ts";
import { serverMessage } from "./errors.ts";
import { PHASES, Progress } from "./ImportDialog.tsx";
import { t } from "./i18n.ts";
import { navigate } from "./navigation.ts";
import { errorMessage } from "./session.tsx";
import { useRefreshWorkspaces, useWorkspace } from "./workspace.tsx";

type ImportJob = Schemas["ImportOut"];

type Stage =
  | { kind: "choose" }
  | { kind: "upload"; progress: number }
  | { kind: "job"; job: ImportJob }
  | { kind: "error"; message: string };

function send(file: File, onProgress: (ratio: number) => void): Promise<ImportJob> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `/api/v1/workspace-imports?name=${encodeURIComponent(file.name)}`);
    xhr.setRequestHeader("Content-Type", "application/zip");
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total);
    };
    xhr.onerror = () =>
      reject(new Error(t("Upload interrupted: check the connection to the server.")));
    xhr.onload = () => {
      if (xhr.status === 202) resolve(JSON.parse(xhr.responseText) as ImportJob);
      else {
        const fallback =
          xhr.status === 413
            ? t("Archive too large for this server.")
            : t("The server refused the archive ({{status}}).", { status: xhr.status });
        let body: unknown = null;
        try {
          body = JSON.parse(xhr.responseText);
        } catch {
          // not JSON: the fallback says the status
        }
        reject(new Error(errorMessage(body, fallback)));
      }
    };
    xhr.send(file);
  });
}

export function WorkspaceImportDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const instance = useInstance();
  const { select } = useWorkspace();
  const refresh = useRefreshWorkspaces();
  const [file, setFile] = useState<File | null>(null);
  const [stage, setStage] = useState<Stage>({ kind: "choose" });
  const input = useRef<HTMLInputElement>(null);
  const jobId = stage.kind === "job" ? stage.job.id : null;
  const running =
    stage.kind === "job" && (stage.job.status === "pending" || stage.job.status === "running");
  const limit = instance.data?.max_import_bytes;

  useEffect(() => {
    if (!jobId || !running) return;
    let active = true;
    const timer = window.setInterval(async () => {
      const { data } = await api.GET("/api/v1/imports/{import_id}", {
        params: { path: { import_id: jobId } },
      });
      if (!active || !data) return;
      setStage({ kind: "job", job: data });
      // The new workspace appears in the list as soon as it exists.
      if (data.status === "done") void refresh();
    }, 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [jobId, running, refresh]);

  function reset() {
    setFile(null);
    setStage({ kind: "choose" });
  }

  async function start() {
    if (!file) return;
    if (limit && file.size > limit) {
      setStage({
        kind: "error",
        message: t("Archive too large: {{size}} at most.", { size: formatSize(limit) }),
      });
      return;
    }
    setStage({ kind: "upload", progress: 0 });
    try {
      const job = await send(file, (progress) => setStage({ kind: "upload", progress }));
      setStage({ kind: "job", job });
      void refresh();
    } catch (error) {
      setStage({ kind: "error", message: errorMessage(error, t("The import failed.")) });
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next && !running && stage.kind !== "upload") reset();
        onOpenChange(next);
      }}
      title={t("Import a Trameo workspace")}
      description={t(
        "A .trameo file exported from a Trameo server becomes a new shared workspace, which you own. Members and their roles are not carried over: invite them again.",
      )}
    >
      {stage.kind === "choose" || stage.kind === "error" ? (
        <div className="flex flex-col gap-4 text-sm">
          <input
            ref={input}
            type="file"
            accept=".trameo"
            className="sr-only"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
          <button
            type="button"
            onClick={() => input.current?.click()}
            className="flex items-center gap-3 rounded-md border border-dashed border-border px-3 py-4 text-left hover:bg-bg-hover"
          >
            <FileArchive className="size-5 shrink-0 text-fg-faint" />
            <span className="min-w-0 flex-1 truncate">
              {file ? file.name : t("Choose a .trameo file")}
            </span>
            {file && <span className="text-fg-faint">{formatSize(file.size)}</span>}
          </button>
          {limit ? (
            <p className="text-fg-faint">
              {`.trameo${t(" · {{size}} at most", { size: formatSize(limit) })}`}
            </p>
          ) : null}
          {stage.kind === "error" && (
            <p role="alert" className="text-danger">
              {stage.message}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => onOpenChange(false)}>
              {t("Cancel")}
            </Button>
            <Button onClick={start} disabled={!file}>
              <Upload className="size-3.5" />
              {t("Import")}
            </Button>
          </div>
        </div>
      ) : stage.kind === "upload" ? (
        <Progress label={t("Uploading the archive")} ratio={stage.progress} />
      ) : (
        <JobView
          job={stage.job}
          onOpen={() => {
            select(stage.job.workspace_id);
            navigate("/");
            onOpenChange(false);
            reset();
          }}
          onAgain={reset}
        />
      )}
    </Dialog>
  );
}

function JobView({
  job,
  onOpen,
  onAgain,
}: {
  job: ImportJob;
  onOpen: () => void;
  onAgain: () => void;
}) {
  if (job.status === "pending" || job.status === "running") {
    return (
      <Progress
        label={PHASES[job.phase] ?? t("Waiting")}
        ratio={job.total > 0 ? job.done / job.total : null}
      />
    );
  }
  if (job.status !== "done") {
    return (
      <div className="flex flex-col gap-3 text-sm">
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
  const report = job.report as {
    pages?: number;
    databases?: number;
    folders?: number;
    files?: number;
    people_missing?: string[];
    warnings?: string[];
  };
  const missing = report.people_missing ?? [];
  const warnings = report.warnings ?? [];
  return (
    <div className="flex flex-col gap-3 text-sm">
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
      </ul>
      {missing.length > 0 && (
        <p className="text-fg-muted">
          {t("People without an account on this server, shown as former members: {{names}}", {
            names: missing.join(", "),
          })}
        </p>
      )}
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
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onAgain}>
          {t("Import another one")}
        </Button>
        <Button variant="primary" onClick={onOpen}>
          <ArrowRight className="size-3.5" />
          {t("Open the workspace")}
        </Button>
      </div>
    </div>
  );
}
