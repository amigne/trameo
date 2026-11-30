/**
 * Fichiers joints dans l'éditeur (ADR 0008).
 *
 * L'éditeur ne connaît ni l'API ni le stockage du navigateur : l'application lui fournit un
 * `FileHost`, que les blocs lisent dans le stockage de l'éditeur (`fileHostOf`).
 *
 * Convention commune à tous les modules : un attribut de nœud (ou de marque) nommé `fileId`
 * désigne un fichier joint. Le serveur s'en sert pour les références et l'export. Miroir de
 * `server/src/trameo/blocks/files.py`.
 */
import { type Editor, Extension } from "@tiptap/core";
import { useSyncExternalStore } from "react";
import type { BlockNode } from "./contract.ts";

export const FILE_ATTR = "fileId";
export const EXPORT_DIR = "fichiers";
// Caractères remplacés par « - » dans le nom d'un fichier exporté (même règle côté serveur).
// biome-ignore lint/suspicious/noControlCharactersInRegex: caractères de contrôle visés exprès
const UNSAFE = /[\x00-\x20\x7f\\/:*?"<>|()[\]#%]/g;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** Chemin d'un fichier joint dans un export : `fichiers/<8 caractères de l'id>-<nom>`. */
export function exportPath(fileId: string, name: string): string {
  const safe = name.replace(UNSAFE, "-") || "fichier";
  return `${EXPORT_DIR}/${fileId.slice(0, 8)}-${safe}`;
}

export function fileIdOf(attrs: Readonly<Record<string, unknown>> | undefined): string | null {
  const value = attrs?.[FILE_ATTR];
  return typeof value === "string" && UUID.test(value) ? value : null;
}

/** Identifiants des fichiers joints cités par un nœud et ses descendants. */
export function collectFileIds(node: BlockNode): Set<string> {
  const found = new Set<string>();
  const stack: BlockNode[] = [node];
  while (stack.length) {
    const current = stack.pop() as BlockNode;
    const id = fileIdOf(current.attrs);
    if (id) found.add(id);
    for (const mark of current.marks ?? []) {
      const markId = fileIdOf(mark.attrs);
      if (markId) found.add(markId);
    }
    stack.push(...(current.content ?? []));
  }
  return found;
}

/** Ce que les blocs écrivent dans le document pour un fichier joint. */
export interface FileRecord {
  readonly fileId: string;
  readonly name: string;
  readonly mime: string;
  readonly size: number;
}

export type FileStatus =
  /** Gardé sur cet appareil, en attente d'envoi ou en cours (progression de 0 à 1). */
  | { readonly state: "local"; readonly progress: number; readonly online: boolean }
  /** Sur le serveur (ou supposé l'être : envoyé depuis un autre appareil). */
  | { readonly state: "remote" }
  /** Envoi refusé définitivement. */
  | { readonly state: "error"; readonly message: string };

export interface FileHost {
  /** Faux en lecture seule : les blocs n'offrent pas d'ajouter de fichier. */
  readonly canUpload: boolean;
  /** Taille maximale d'un fichier, en octets (null : inconnue). */
  readonly maxSize: number | null;
  /**
   * Garde le fichier sur l'appareil et lance son envoi en arrière-plan. Renvoie de quoi
   * écrire le bloc tout de suite. Lève une `Error` au message lisible si le fichier est refusé.
   */
  add(file: File): FileRecord;
  /** Adresse à afficher : la copie locale tant que l'envoi n'est pas fini, sinon le serveur. */
  url(fileId: string, options?: { download?: boolean }): string;
  status(fileId: string): FileStatus;
  subscribe(fileId: string, listener: () => void): () => void;
  /** Relance un envoi en erreur, ou la lecture d'un fichier pas encore disponible. */
  retry(fileId: string): void;
  /** Affiche un message à l'utilisateur (fichier refusé, par exemple). */
  report(message: string): void;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoFiles: { host: FileHost | null };
  }
}

export const FileSupport = Extension.create<{ host: FileHost | null }>({
  name: "trameoFiles",
  addOptions() {
    return { host: null };
  },
  addStorage() {
    return { host: this.options.host };
  },
});

export function fileHostOf(editor: Editor): FileHost | null {
  return editor.storage.trameoFiles?.host ?? null;
}

const NO_STATUS: FileStatus = { state: "remote" };
const noop = () => {};

export interface FileView {
  /** Adresse à afficher, ou null sans fichier joint (ou sans hôte). */
  url: string | null;
  downloadUrl: string | null;
  status: FileStatus;
}

/** État d'un fichier joint, mis à jour pendant son envoi. */
export function useFile(editor: Editor, fileId: string | null): FileView {
  const host = fileHostOf(editor);
  const status = useSyncExternalStore(
    (listener) => (host && fileId ? host.subscribe(fileId, listener) : noop),
    () => (host && fileId ? host.status(fileId) : NO_STATUS),
  );
  // `status` change quand la copie locale disparaît : l'adresse est relue à chaque rendu.
  if (!host || !fileId) return { url: null, downloadUrl: null, status };
  return {
    url: host.url(fileId),
    downloadUrl: host.url(fileId, { download: true }),
    status,
  };
}

/** Taille lisible : « 12 octets », « 3,4 Ko », « 1,2 Mo ». */
export function formatSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return "";
  if (bytes < 1024) return `${bytes} octet${bytes > 1 ? "s" : ""}`;
  const units = ["Ko", "Mo", "Go", "To"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  const digits = value < 10 ? 1 : 0;
  return `${new Intl.NumberFormat("fr-FR", { maximumFractionDigits: digits }).format(value)} ${units[unit]}`;
}
