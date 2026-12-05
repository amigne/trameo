/**
 * Import from another system (ADR 0010): choice of the source, upload of the archive,
 * progress of the import and report. Everything lands in a new folder of the workspace.
 */
import type { Schemas } from "@trameo/api-client";
import { formatSize } from "@trameo/editor";
import { Button, cn, Dialog } from "@trameo/ui";
import {
  CheckCircle2,
  FileArchive,
  FolderOpen,
  KeyRound,
  TriangleAlert,
  Upload,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api, useInstance } from "./api.ts";
import { serverMessage } from "./errors.ts";
import { t } from "./i18n.ts";
import { navigateToPage } from "./navigation.ts";
import { errorMessage } from "./session.tsx";

type ImportJob = Schemas["ImportOut"];
type SourceId = "obsidian" | "notion" | "joplin" | "affine" | "markdown";
/** Notion also imports through its API, with the token of an internal connection. */
type Method = "archive" | "api";

export const GUIDE_URL = "https://github.com/amigne/trameo/blob/main/docs/import.md";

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

const PHASES: Record<string, string> = {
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

const formatMb = formatSize;

type Stage =
  | { kind: "choose" }
  | { kind: "upload"; progress: number }
  | { kind: "connect" }
  | { kind: "job"; job: ImportJob }
  | { kind: "error"; message: string };

function send(
  workspaceId: string,
  source: SourceId,
  file: File,
  onProgress: (ratio: number) => void,
): Promise<ImportJob> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const name = encodeURIComponent(file.name);
    xhr.open("POST", `/api/v1/workspaces/${workspaceId}/imports?source=${source}&name=${name}`);
    xhr.setRequestHeader("Content-Type", file.type || "application/octet-stream");
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total);
    };
    xhr.onerror = () =>
      reject(new Error(t("Upload interrupted: check the connection to the server.")));
    xhr.onload = () => {
      if (xhr.status === 202) resolve(JSON.parse(xhr.responseText) as ImportJob);
      else if (xhr.status === 413) reject(new Error(t("Archive too large for this server.")));
      else if (xhr.status === 403) reject(new Error(t("Your role does not allow importing here.")));
      else {
        const fallback = t("The server refused the archive ({{status}}).", { status: xhr.status });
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
  useEffect(() => {
    if (!jobId || !running) return;
    let active = true;
    const timer = window.setInterval(async () => {
      const { data } = await api.GET("/api/v1/imports/{import_id}", {
        params: { path: { import_id: jobId } },
      });
      if (active && data) setStage({ kind: "job", job: data });
    }, 1000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [jobId, running]);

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
    const { data, error, response } = await api.POST(
      "/api/v1/workspaces/{workspace_id}/imports/notion",
      { params: { path: { workspace_id: workspaceId } }, body: { token: secret } },
    );
    if (data) {
      setStage({ kind: "job", job: data });
      return;
    }
    setStage({
      kind: "error",
      message:
        response.status === 403
          ? t("Your role does not allow importing here.")
          : errorMessage(
              error,
              t("The server refused the import ({{status}}).", { status: response.status }),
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

function Progress({ label, ratio }: { label: string; ratio: number | null }) {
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

function JobView({
  job,
  onOpen,
  onAgain,
}: {
  job: ImportJob;
  onOpen: (folderId: string) => void;
  onAgain: () => void;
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
  if (job.status !== "done") {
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
  const report = job.report as {
    pages?: number;
    databases?: number;
    whiteboards?: number;
    folders?: number;
    files?: number;
    imported_blocks?: number;
    tags?: string[];
    warnings?: string[];
  };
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
        {(report.whiteboards ?? 0) > 0 && (
          <li>{t("{{count}} whiteboards", { count: report.whiteboards ?? 0 })}</li>
        )}
        <li>{t("{{count}} attached files", { count: report.files ?? 0 })}</li>
        {(report.tags?.length ?? 0) > 0 && (
          <li>{t("{{count}} tags", { count: report.tags?.length ?? 0 })}</li>
        )}
        {(report.imported_blocks ?? 0) > 0 && (
          <li>
            {t("{{count}} imported blocks (content kept as it is, to convert by hand if needed)", {
              count: report.imported_blocks ?? 0,
            })}
          </li>
        )}
      </ul>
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
          {t("Import something else")}
        </Button>
        {job.folder_id && (
          <Button onClick={() => job.folder_id && onOpen(job.folder_id)}>
            <FolderOpen className="size-3.5" />
            {t("Open the folder")}
          </Button>
        )}
      </div>
    </div>
  );
}
