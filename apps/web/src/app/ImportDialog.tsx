import { formatSize } from "@trameo/editor";
import { Button, cn, Dialog } from "@trameo/ui";
import { FileArchive, FolderOpen, KeyRound, Upload } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { answered, api, useInstance } from "./api.ts";
import { t } from "./i18n.ts";
import {
  type ImportJob,
  JobDone,
  JobFailed,
  type JobReport,
  PeopleStep,
  PHASES,
  Progress,
  startedJob,
  useJobProgress,
} from "./import-job.tsx";
import { navigateToPage } from "./navigation.ts";
import { errorMessage, useUser } from "./session.tsx";
import { uploadFile } from "./upload.ts";

type SourceId = "obsidian" | "notion" | "joplin" | "affine" | "markdown";
/** Notion also imports through its API, with the token of an internal connection. */
type Method = "archive" | "api";

const GUIDE_URL = "https://github.com/amigne/trameo/blob/master/docs/import.md";

interface SourceInfo {
  id: SourceId;
  label: string;
  accept: string;
  how: string;
}

const SOURCES: readonly [SourceInfo, ...SourceInfo[]] = [
  {
    id: "obsidian",
    label: "Obsidian",
    accept: ".zip",
    get how() {
      return t("Compress the vault folder into a .zip (right-click on the folder, “Compress”).");
    },
  },
  {
    id: "notion",
    label: "Notion",
    accept: ".zip",
    get how() {
      return t("Settings › Workspace › Export all workspace content, format “Markdown & CSV”.");
    },
  },
  {
    id: "joplin",
    label: "Joplin",
    accept: ".jex,.zip,.tar",
    get how() {
      return t("File › Export all › “JEX - Joplin Export File”.");
    },
  },
  {
    id: "affine",
    label: "AFFiNE",
    accept: ".affine,.zip",
    get how() {
      return t(
        "Desktop app: workspace settings › Storage and export › Full backup. The .affine imports as it is (folders, tags, files).",
      );
    },
  },
  {
    id: "markdown",
    label: "Markdown",
    accept: ".zip",
    get how() {
      return t("A .zip of .md files; folders become folders, images follow.");
    },
  },
];

const NOTION_INTEGRATIONS = "https://app.notion.com/developers/connections";

const formatMb = formatSize;

type Stage =
  | { kind: "choose" }
  | { kind: "upload"; progress: number }
  | { kind: "connect" }
  | { kind: "job"; job: ImportJob }
  | { kind: "error"; message: string };

async function send(
  workspaceId: string,
  source: SourceId,
  file: File,
  onProgress: (ratio: number) => void,
): Promise<ImportJob> {
  const name = encodeURIComponent(file.name);
  const upload = uploadFile(
    "POST",
    `/api/v1/workspaces/${workspaceId}/imports?source=${source}&name=${name}`,
    file.type || "application/octet-stream",
    file,
    onProgress,
  );
  return startedJob(upload, t("Your role does not allow importing here."));
}

export function ImportDialog({
  workspaceId,
  open,
  onOpenChange,
}: {
  workspaceId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const instance = useInstance();
  const maxSize = instance.data?.max_import_bytes ?? null;
  const [source, setSource] = useState<SourceId>("obsidian");
  const [method, setMethod] = useState<Method>("api");
  const [token, setToken] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [stage, setStage] = useState<Stage>({ kind: "choose" });
  const input = useRef<HTMLInputElement>(null);
  const current = SOURCES.find((s) => s.id === source) ?? SOURCES[0];
  const viaApi = source === "notion" && method === "api";
  const jobId = stage.kind === "job" ? stage.job.id : null;
  const running =
    stage.kind === "upload" ||
    (stage.kind === "job" && (stage.job.status === "pending" || stage.job.status === "running"));

  // Progress of the import: the status is read again every second until the end.
  useJobProgress(jobId, running, (job) => setStage({ kind: "job", job }));

  // An import of yours waiting for answers about people (#26) is shown again on opening.
  const userId = useUser().id;
  const choosing = stage.kind === "choose";
  useEffect(() => {
    if (!open || !choosing) return;
    let active = true;
    void api
      .GET("/api/v1/workspaces/{workspace_id}/imports", {
        params: { path: { workspace_id: workspaceId } },
      })
      .then(({ data }) => {
        const waiting = data?.find((job) => job.status === "waiting" && job.user_id === userId);
        if (active && waiting) setStage({ kind: "job", job: waiting });
      });
    return () => {
      active = false;
    };
  }, [open, choosing, workspaceId, userId]);

  const reset = () => {
    setStage({ kind: "choose" });
    setFile(null);
    setToken("");
    if (input.current) input.current.value = "";
  };

  const startNotion = async () => {
    const secret = token.trim();
    if (!secret) return;
    setStage({ kind: "connect" });
    // The token does not stay in the window: it only serves this import.
    setToken("");
    const { data, error, response } = await answered(
      api.POST("/api/v1/workspaces/{workspace_id}/imports/notion", {
        params: { path: { workspace_id: workspaceId } },
        body: { token: secret },
      }),
    );
    if (data) {
      setStage({ kind: "job", job: data });
      return;
    }
    setStage({
      kind: "error",
      message:
        response?.status === 403
          ? t("Your role does not allow importing here.")
          : errorMessage(
              error,
              t("The server refused the import ({{status}}).", { status: response?.status }),
            ),
    });
  };

  const start = async () => {
    if (viaApi) {
      await startNotion();
      return;
    }
    if (!file) return;
    if (maxSize !== null && file.size > maxSize) {
      setStage({
        kind: "error",
        message: t("Archive too large: {{size}} at most.", { size: formatMb(maxSize) }),
      });
      return;
    }
    setStage({ kind: "upload", progress: 0 });
    try {
      const job = await send(workspaceId, source, file, (progress) =>
        setStage({ kind: "upload", progress }),
      );
      setStage({ kind: "job", job });
    } catch (error) {
      setStage({ kind: "error", message: (error as Error).message });
    }
  };

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        // The import goes on on the server even if the window closes.
        if (!next && !running) reset();
        onOpenChange(next);
      }}
      title={t("Import notes")}
      description={t("Pages arrive in a new folder of this workspace. Nothing is replaced.")}
      className="w-[min(560px,calc(100vw-2rem))]"
    >
      {stage.kind === "choose" || stage.kind === "error" ? (
        <div className="flex flex-col gap-4">
          <fieldset>
            <legend className="mb-2 font-medium text-fg">{t("From")}</legend>
            <div className="grid grid-cols-3 gap-1.5 sm:grid-cols-5">
              {SOURCES.map((s) => (
                <label
                  key={s.id}
                  className={cn(
                    "flex cursor-pointer items-center justify-center rounded-md border px-2 py-2 text-center font-medium",
                    s.id === source
                      ? "border-accent bg-accent-subtle text-fg"
                      : "border-border text-fg-muted hover:bg-bg-hover",
                  )}
                >
                  <input
                    type="radio"
                    name="import-source"
                    value={s.id}
                    checked={s.id === source}
                    onChange={() => setSource(s.id)}
                    className="sr-only"
                  />
                  {s.label}
                </label>
              ))}
            </div>
            {source === "notion" && (
              <fieldset className="mt-3 flex gap-1.5">
                <legend className="sr-only">{t("Import method")}</legend>
                {(
                  [
                    ["api", t("Notion connection")],
                    ["archive", t("Export archive")],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={method === value}
                    onClick={() => setMethod(value)}
                    className={cn(
                      "flex-1 rounded-md border px-2 py-1.5 font-medium",
                      method === value
                        ? "border-accent bg-accent-subtle text-fg"
                        : "border-border text-fg-muted hover:bg-bg-hover",
                    )}
                  >
                    {label}
                  </button>
                ))}
              </fieldset>
            )}
            {!viaApi && (
              <p className="mt-2 text-fg-muted">
                {current.how}{" "}
                <a
                  href={GUIDE_URL}
                  target="_blank"
                  rel="noreferrer"
                  className="text-accent underline"
                >
                  {t("Import guide")}
                </a>
              </p>
            )}
          </fieldset>
          {viaApi ? (
            <div className="flex flex-col gap-2">
              <ol className="list-decimal pl-5 text-fg-muted">
                <li>
                  {t("In")}{" "}
                  <a
                    href={NOTION_INTEGRATIONS}
                    target="_blank"
                    rel="noreferrer"
                    className="text-accent underline"
                  >
                    {t("Notion's developer portal")}
                  </a>
                  {t(", “New connection”, method “API token”, then “Create connection”.")}
                </li>
                <li>
                  {t(
                    "“Content access” tab › “Edit access”: choose the pages to import. Their subpages and databases follow.",
                  )}
                </li>
                <li>{t("“Configuration” tab: copy the token (“ntn_…”) here.")}</li>
              </ol>
              <label className="flex flex-col gap-1">
                <span className="font-medium text-fg">{t("Connection token")}</span>
                <span className="relative">
                  <KeyRound className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-fg-faint" />
                  <input
                    type="password"
                    autoComplete="off"
                    spellCheck={false}
                    value={token}
                    onChange={(event) => setToken(event.target.value)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter") void start();
                    }}
                    placeholder="ntn_…"
                    className="h-9 w-full rounded-md border border-border bg-bg pr-3 pl-8 text-fg outline-none focus:border-accent"
                  />
                </span>
              </label>
              <p className="text-fg-faint">
                {t(
                  "The token serves this import only: Trameo does not keep it. You can delete the connection in Notion once the import is done.",
                )}{" "}
                <a
                  href={GUIDE_URL}
                  target="_blank"
                  rel="noreferrer"
                  className="text-accent underline"
                >
                  {t("Import guide")}
                </a>
              </p>
            </div>
          ) : (
            <div>
              <input
                ref={input}
                type="file"
                accept={current.accept}
                aria-label={t("Archive to import")}
                className="sr-only"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
              />
              <button
                type="button"
                onClick={() => input.current?.click()}
                className="flex w-full items-center gap-3 rounded-lg border border-dashed border-border-strong px-4 py-4 text-left hover:bg-bg-hover"
              >
                <FileArchive className="size-5 shrink-0 text-fg-muted" />
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium text-fg">
                    {file ? file.name : t("Choose the archive…")}
                  </span>
                  <span className="block text-fg-faint">
                    {file
                      ? formatSize(file.size)
                      : `${current.accept.replaceAll(",", ", ")}${maxSize ? t(" · {{size}} at most", { size: formatMb(maxSize) }) : ""}`}
                  </span>
                </span>
              </button>
            </div>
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
            <Button onClick={start} disabled={viaApi ? !token.trim() : !file}>
              <Upload className="size-3.5" />
              {t("Import")}
            </Button>
          </div>
        </div>
      ) : stage.kind === "upload" ? (
        <Progress label={t("Uploading the archive")} ratio={stage.progress} />
      ) : stage.kind === "connect" ? (
        <Progress label={t("Notion connection")} ratio={null} />
      ) : (
        <JobView
          job={stage.job}
          onJob={(job) => setStage({ kind: "job", job })}
          onOpen={(folderId) => {
            onOpenChange(false);
            reset();
            navigateToPage(folderId);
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
  onJob,
}: {
  job: ImportJob;
  onOpen: (folderId: string) => void;
  onAgain: () => void;
  onJob: (job: ImportJob) => void;
}) {
  if (job.status === "pending" || job.status === "running") {
    const reading = job.source === "notion-api" && job.phase === "reading";
    const label = reading
      ? job.total > 0
        ? t("Reading Notion pages ({{done}} of {{total}})", { done: job.done, total: job.total })
        : t("Reading Notion pages…")
      : (PHASES[job.phase] ?? t("Waiting"));
    return <Progress label={label} ratio={job.total > 0 ? job.done / job.total : null} />;
  }
  if (job.status === "waiting") {
    return <PeopleStep job={job} onJob={onJob} onCancelled={onAgain} />;
  }
  if (job.status !== "done") return <JobFailed job={job} onAgain={onAgain} />;
  const report = job.report as JobReport & { imported_blocks?: number; tags?: string[] };
  return (
    <JobDone
      report={report}
      more={
        <>
          {(report.tags?.length ?? 0) > 0 && (
            <li>{t("{{count}} tags", { count: report.tags?.length ?? 0 })}</li>
          )}
          {(report.imported_blocks ?? 0) > 0 && (
            <li>
              {t(
                "{{count}} imported blocks (content kept as it is, to convert by hand if needed)",
                { count: report.imported_blocks ?? 0 },
              )}
            </li>
          )}
        </>
      }
      actions={
        <>
          <Button variant="ghost" onClick={onAgain}>
            {t("Import something else")}
          </Button>
          {job.folder_id && (
            <Button onClick={() => job.folder_id && onOpen(job.folder_id)}>
              <FolderOpen className="size-3.5" />
              {t("Open the folder")}
            </Button>
          )}
        </>
      }
    />
  );
}
