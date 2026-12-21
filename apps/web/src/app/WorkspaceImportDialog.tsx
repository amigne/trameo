import { formatSize } from "@trameo/editor";
import { Button, Dialog } from "@trameo/ui";
import { ArrowRight, FileArchive, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { useInstance } from "./api.ts";
import { t } from "./i18n.ts";
import {
  type ImportJob,
  JobDone,
  JobFailed,
  type JobReport,
  PHASES,
  Progress,
  startedJob,
  useJobProgress,
} from "./import-job.tsx";
import { navigate } from "./navigation.ts";
import { errorMessage } from "./session.tsx";
import { uploadFile } from "./upload.ts";
import { useRefreshWorkspaces, useWorkspace } from "./workspace.tsx";

type Stage =
  | { kind: "choose" }
  | { kind: "upload"; progress: number }
  | { kind: "job"; job: ImportJob }
  | { kind: "error"; message: string };

async function send(file: File, onProgress: (ratio: number) => void): Promise<ImportJob> {
  const upload = uploadFile(
    "POST",
    `/api/v1/workspace-imports?name=${encodeURIComponent(file.name)}`,
    "application/zip",
    file,
    onProgress,
  );
  return startedJob(upload);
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

  useJobProgress(jobId, running, (job) => {
    setStage({ kind: "job", job });
    // The new workspace appears in the list as soon as it exists.
    if (job.status === "done") void refresh();
  });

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
      <div className="text-sm">
        <JobFailed job={job} onAgain={onAgain} />
      </div>
    );
  }
  const report = job.report as JobReport & { people_missing?: string[] };
  const missing = report.people_missing ?? [];
  return (
    <div className="text-sm">
      <JobDone
        report={report}
        notes={
          missing.length > 0 && (
            <p className="text-fg-muted">
              {t("People without an account on this server, shown as former members: {{names}}", {
                names: missing.join(", "),
              })}
            </p>
          )
        }
        actions={
          <>
            <Button variant="ghost" onClick={onAgain}>
              {t("Import another one")}
            </Button>
            <Button variant="primary" onClick={onOpen}>
              <ArrowRight className="size-3.5" />
              {t("Open the workspace")}
            </Button>
          </>
        }
      />
    </div>
  );
}
