/**
 * Import depuis un autre système (ADR 0010) : choix de la source, envoi de l'archive,
 * suivi de l'import et rapport. Tout arrive dans un nouveau dossier de l'espace.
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
import { navigateToPage } from "./navigation.ts";

type ImportJob = Schemas["ImportOut"];
type SourceId = "obsidian" | "notion" | "joplin" | "affine" | "markdown";
/** Notion s'importe aussi par son API, avec le jeton d'une connexion interne. */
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
    how: "Compressez le dossier du coffre en .zip (clic droit sur le dossier, « Compresser »).",
  },
  {
    id: "notion",
    label: "Notion",
    accept: ".zip",
    how: "Paramètres › Espace de travail › Exporter tout le contenu, format « Markdown & CSV ».",
  },
  {
    id: "joplin",
    label: "Joplin",
    accept: ".jex,.zip,.tar",
    how: "Fichier › Exporter tout › « JEX - Joplin Export File ».",
  },
  {
    id: "affine",
    label: "AFFiNE",
    accept: ".affine,.zip",
    how: "Application de bureau : réglages de l'espace › Stockage et exportation › Sauvegarde complète. Le .affine s'importe tel quel (dossiers, tags, fichiers).",
  },
  {
    id: "markdown",
    label: "Markdown",
    accept: ".zip",
    how: "Un .zip de fichiers .md ; les dossiers deviennent des dossiers, les images suivent.",
  },
];

const NOTION_INTEGRATIONS = "https://app.notion.com/developers/connections";

const PHASES: Record<string, string> = {
  lecture: "Lecture de l'archive",
  fichiers: "Envoi des pièces jointes",
  pages: "Écriture des pages",
  arbre: "Ajout à l'arborescence",
};

function formatMb(bytes: number): string {
  return `${Math.round(bytes / 1024 / 1024)} Mo`;
}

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
    xhr.onerror = () => reject(new Error("Envoi interrompu : vérifiez la connexion au serveur."));
    xhr.onload = () => {
      if (xhr.status === 202) resolve(JSON.parse(xhr.responseText) as ImportJob);
      else if (xhr.status === 413) reject(new Error("Archive trop volumineuse pour ce serveur."));
      else if (xhr.status === 403) reject(new Error("Votre rôle ne permet pas d'importer ici."));
      else reject(new Error(`Le serveur a refusé l'archive (${xhr.status}).`));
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

  // Suivi de l'import : l'état est relu chaque seconde jusqu'à la fin.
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
    // Le jeton ne reste pas dans la fenêtre : il ne sert qu'à cet import.
    setToken("");
    const { data, error, response } = await api.POST(
      "/api/v1/workspaces/{workspace_id}/imports/notion",
      { params: { path: { workspace_id: workspaceId } }, body: { token: secret } },
    );
    if (data) {
      setStage({ kind: "job", job: data });
      return;
    }
    const detail = (error as { detail?: unknown } | undefined)?.detail;
    setStage({
      kind: "error",
      message:
        response.status === 403
          ? "Votre rôle ne permet pas d'importer ici."
          : typeof detail === "string"
            ? detail
            : `Le serveur a refusé l'import (${response.status}).`,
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
        message: `Archive trop volumineuse : ${formatMb(maxSize)} au plus.`,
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
        // L'import continue sur le serveur même si la fenêtre se ferme.
        if (!next && !running) reset();
        onOpenChange(next);
      }}
      title="Importer des notes"
      description="Les pages arrivent dans un nouveau dossier de cet espace. Rien n'est remplacé."
      className="w-[min(560px,calc(100vw-2rem))]"
    >
      {stage.kind === "choose" || stage.kind === "error" ? (
        <div className="flex flex-col gap-4">
          <fieldset>
            <legend className="mb-2 font-medium text-fg">Depuis</legend>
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
                <legend className="sr-only">Méthode d'import</legend>
                {(
                  [
                    ["api", "Connexion à Notion"],
                    ["archive", "Archive d'export"],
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
                  Guide d'import
                </a>
              </p>
            )}
          </fieldset>
          {viaApi ? (
            <div className="flex flex-col gap-2">
              <ol className="list-decimal pl-5 text-fg-muted">
                <li>
                  Dans{" "}
                  <a
                    href={NOTION_INTEGRATIONS}
                    target="_blank"
                    rel="noreferrer"
                    className="text-accent underline"
                  >
                    le portail développeur de Notion
                  </a>
                  , « New connection », méthode « API token », puis « Create connection ».
                </li>
                <li>
                  Onglet « Content access » › « Edit access » : choisissez les pages à importer.
                  Leurs sous-pages et leurs bases suivent.
                </li>
                <li>Onglet « Configuration » : copiez le jeton (« ntn_… ») ici.</li>
              </ol>
              <label className="flex flex-col gap-1">
                <span className="font-medium text-fg">Jeton de la connexion</span>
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
                Le jeton sert à cet import seulement : Trameo ne l'enregistre pas. Vous pouvez
                supprimer la connexion dans Notion une fois l'import terminé.{" "}
                <a
                  href={GUIDE_URL}
                  target="_blank"
                  rel="noreferrer"
                  className="text-accent underline"
                >
                  Guide d'import
                </a>
              </p>
            </div>
          ) : (
            <div>
              <input
                ref={input}
                type="file"
                accept={current.accept}
                aria-label="Archive à importer"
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
                    {file ? file.name : "Choisir l'archive…"}
                  </span>
                  <span className="block text-fg-faint">
                    {file
                      ? formatSize(file.size)
                      : `${current.accept.replaceAll(",", ", ")}${maxSize ? ` · ${formatMb(maxSize)} au plus` : ""}`}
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
              Annuler
            </Button>
            <Button onClick={start} disabled={viaApi ? !token.trim() : !file}>
              <Upload className="size-3.5" />
              Importer
            </Button>
          </div>
        </div>
      ) : stage.kind === "upload" ? (
        <Progress label="Envoi de l'archive" ratio={stage.progress} />
      ) : stage.kind === "connect" ? (
        <Progress label="Connexion à Notion" ratio={null} />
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
        L'import continue sur le serveur si vous fermez cette fenêtre.
      </p>
    </div>
  );
}

function plural(count: number, one: string, many: string): string {
  return `${count} ${count > 1 ? many : one}`;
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
    const reading = job.source === "notion-api" && job.phase === "lecture";
    const label = reading
      ? `Lecture des pages Notion${job.total > 0 ? ` (${job.done} sur ${job.total})` : "…"}`
      : (PHASES[job.phase] ?? "En attente");
    return <Progress label={label} ratio={job.total > 0 ? job.done / job.total : null} />;
  }
  if (job.status !== "done") {
    return (
      <div className="flex flex-col gap-3">
        <p role="alert" className="flex items-start gap-2 text-danger">
          <TriangleAlert className="mt-0.5 size-4 shrink-0" />
          {job.error ?? "L'import a échoué."}
        </p>
        <div className="flex justify-end">
          <Button onClick={onAgain}>Recommencer</Button>
        </div>
      </div>
    );
  }
  const report = job.report as {
    pages?: number;
    databases?: number;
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
        Import terminé
      </p>
      <ul className="list-disc pl-5 text-fg-muted">
        <li>{plural(report.pages ?? 0, "page", "pages")}</li>
        <li>{plural(report.folders ?? 0, "dossier", "dossiers")}</li>
        {(report.databases ?? 0) > 0 && (
          <li>{plural(report.databases ?? 0, "base de données", "bases de données")}</li>
        )}
        <li>{plural(report.files ?? 0, "fichier joint", "fichiers joints")}</li>
        {(report.tags?.length ?? 0) > 0 && (
          <li>{plural(report.tags?.length ?? 0, "tag", "tags")}</li>
        )}
        {(report.imported_blocks ?? 0) > 0 && (
          <li>
            {plural(report.imported_blocks ?? 0, "bloc importé", "blocs importés")} (contenu gardé
            tel quel, à convertir à la main si besoin)
          </li>
        )}
      </ul>
      {warnings.length > 0 && (
        <details className="rounded-md border border-border bg-bg-subtle px-3 py-2">
          <summary className="cursor-pointer font-medium text-fg">
            {plural(warnings.length, "avertissement", "avertissements")}
          </summary>
          <ul className="mt-2 max-h-48 list-disc overflow-y-auto pl-5 text-fg-muted">
            {warnings.map((warning, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: liste figée, sans réordonnancement.
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </details>
      )}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onAgain}>
          Importer autre chose
        </Button>
        {job.folder_id && (
          <Button onClick={() => job.folder_id && onOpen(job.folder_id)}>
            <FolderOpen className="size-3.5" />
            Ouvrir le dossier
          </Button>
        )}
      </div>
    </div>
  );
}
