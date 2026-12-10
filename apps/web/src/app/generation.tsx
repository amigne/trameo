/**
 * Restore generation (ADR 0019). The local copies of an account belong to one generation
 * of the instance; after a backup restore the server has another one. The client then
 * pushes nothing: it checks what the restored server lacks, offers it for download, deletes
 * its local copies and reloads them from the server.
 */

import { yXmlFragmentToProsemirrorJSON } from "@tiptap/y-tiptap";
import type { BlockNode } from "@trameo/editor";
import { currentFormats, dateTimeFormat } from "@trameo/i18n";
import { clearLocalDocuments, localDocumentIds } from "@trameo/sync/indexeddb";
import { type LocalDocument, probeLocalDocuments } from "@trameo/sync/probe";
import { Button, Dialog } from "@trameo/ui";
import { DATABASE_KIND, readTree, type TreeSnapshot } from "@trameo/workspace";
import { useState, useSyncExternalStore } from "react";
import * as Y from "yjs";
import { registry } from "../modules.ts";
import { api } from "./api.ts";
import { pendingFileNames, startFiles, stopFiles } from "./files.ts";
import { t } from "./i18n.ts";
import { connectSync, stopSync, syncUrl } from "./sync.ts";
import { pageLabel } from "./workspace.tsx";

const KEEP = new Set(["trameo.theme", "trameo.user"]);

function key(account: string): string {
  return `trameo.generation.${account}`;
}

function stored(account: string): string | null {
  try {
    return localStorage.getItem(key(account));
  } catch {
    return null;
  }
}

function store(account: string, generation: string): void {
  try {
    localStorage.setItem(key(account), generation);
  } catch {
    // Without storage, the next start checks again; nothing is pushed meanwhile.
  }
}

/** Current generation of the instance, or null when the server cannot be reached. */
async function currentGeneration(): Promise<string | null> {
  try {
    const { data } = await api.GET("/api/v1/instance");
    return data?.generation ?? null;
  } catch {
    return null;
  }
}

/** Whether the device knows the generation of the account's local copies. */
export function hasGeneration(account: string): boolean {
  return stored(account) !== null;
}

let checking: string | null = null;

/** Sync stopped (sign-out, other account): the next start checks again. */
export function forgetGenerationCheck(): void {
  checking = null;
}

/**
 * Starts sync and the file queue for an account once the generation of its local copies is
 * checked. Offline, it connects with the stored one: the server refuses it later if needed.
 */
export async function startWithGeneration(account: string): Promise<void> {
  if (checking === account) return;
  checking = account;
  const current = await currentGeneration();
  const known = stored(account);
  if (current === null || current === known) {
    connectSync(current ?? known, (next) => void startOver(account, next));
    startFiles(account).resume();
    return;
  }
  if (known === null) {
    // First start with the mechanism, or a new device: nothing local, nothing to check.
    const local = await localDocumentIds(account);
    const files = await pendingFileNames(account);
    // Another tab of the account may have checked it meanwhile: it stores the generation
    // before opening any local copy, so copies listed here are its own (#171).
    const now = stored(account);
    if (now !== null && now === current) {
      connectSync(current, (next) => void startOver(account, next));
      startFiles(account).resume();
      return;
    }
    if (local.length === 0 && files.length === 0) {
      store(account, current);
      connectSync(current, (next) => void startOver(account, next));
      startFiles(account).resume();
      return;
    }
  }
  await startOver(account, current);
}

/** Local copies of another generation: offer what the server lacks, then start over. */
export async function startOver(account: string, generation: string): Promise<void> {
  stopSync();
  stopFiles();
  let docs: LocalDocument[] = [];
  try {
    docs = await probeLocalDocuments({ url: syncUrl(), generation, account });
  } catch {
    // Session gone or another restore meanwhile: the next start checks again.
    location.reload();
    return;
  }
  const lost = docs.filter((d) => d.missing);
  const files = await pendingFileNames(account);
  if (lost.length > 0 || files.length > 0) {
    await ask({ lost, files, trees: trees(docs) });
  }
  await clearLocalDocuments(account);
  try {
    for (const k of Object.keys(localStorage)) {
      if (k.startsWith("trameo.") && !KEEP.has(k)) localStorage.removeItem(k);
    }
  } catch {
    // idem
  }
  store(account, generation);
  location.reload();
}

/**
 * A workspace root document: its `pages` entries are tree items (with an order). A database
 * document also has a `pages` map, holding only row values.
 */
function isRoot(doc: Y.Doc): boolean {
  if (!doc.share.has("pages")) return false;
  for (const entry of doc.getMap("pages").values()) {
    if (entry instanceof Y.Map && entry.has("order")) return true;
  }
  return false;
}

/** Workspace trees found among the local documents. */
function trees(docs: readonly LocalDocument[]): TreeSnapshot[] {
  return docs.filter((d) => isRoot(d.doc)).map((d) => readTree(d.doc));
}

function describe(doc: LocalDocument, all: readonly TreeSnapshot[]) {
  for (const tree of all) {
    const record = tree.get(doc.id);
    if (record) return { title: pageLabel(record.title), kind: record.kind };
  }
  if (isRoot(doc.doc)) return { title: t("Tree of a workspace"), kind: "root" };
  return { title: `Document ${doc.id}`, kind: "unknown" };
}

/** One Markdown file with the local version of every page the server lacks. */
export function lostChangesMarkdown(
  lost: readonly LocalDocument[],
  files: readonly string[],
  all: readonly TreeSnapshot[],
): string {
  const aliases = (id: string) => {
    for (const tree of all) {
      const record = tree.get(id);
      if (record) return record.aliases;
    }
    return null;
  };
  const title = (id: string) => {
    for (const tree of all) {
      const record = tree.get(id);
      if (record) return pageLabel(record.title);
    }
    return null;
  };
  const parts = [
    `# ${t("Changes missing from the restored instance")}`,
    "",
    t("Exported on {{date}}, before erasing the local copies of this device.", {
      date: dateTimeFormat(currentFormats(), { dateStyle: "medium", timeStyle: "short" }).format(
        new Date(),
      ),
    }),
  ];
  for (const doc of lost) {
    const { title: name, kind } = describe(doc, all);
    parts.push("", "---", "", `## ${name}`, "");
    if (kind === DATABASE_KIND) {
      parts.push(t("_Database changed: columns and values not exported._"));
    } else if (kind === "root") {
      parts.push(t("_Tree changed (titles, tags, properties): not exported._"));
    } else {
      const json = yXmlFragmentToProsemirrorJSON(doc.doc.getXmlFragment("content")) as BlockNode;
      parts.push(
        registry.toMarkdown(json, { pageTitle: title, pageAliases: aliases }).trim() ||
          t("_Empty page._"),
      );
    }
  }
  if (files.length > 0) {
    parts.push("", "---", "", `## ${t("Files that had not been uploaded")}`, "");
    for (const name of files) parts.push(`- ${name}`);
  }
  return `${parts.join("\n")}\n`;
}

// --- Window ----------------------------------------------------------------------

interface Question {
  lost: readonly LocalDocument[];
  files: readonly string[];
  trees: readonly TreeSnapshot[];
  done: () => void;
}

let question: Question | null = null;
const listeners = new Set<() => void>();

function ask(q: Omit<Question, "done">): Promise<void> {
  return new Promise((resolve) => {
    question = {
      ...q,
      done: () => {
        question = null;
        for (const listener of listeners) listener();
        resolve();
      },
    };
    for (const listener of listeners) listener();
  });
}

function download(text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `trameo-modifications-${new Date().toISOString().slice(0, 10)}.md`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** The window shown when local copies hold changes the restored instance lacks. */
export function GenerationDialog() {
  const q = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => question,
  );
  const [saved, setSaved] = useState(false);
  if (!q) return null;
  const names = q.lost.map((doc) => describe(doc, q.trees).title);
  return (
    <Dialog
      open
      onOpenChange={() => {}}
      title={t("The instance was restored")}
      description={t(
        "This device holds changes missing from the restored backup. They will not be sent again: download them if you want to keep them.",
      )}
    >
      <div className="flex flex-col gap-3">
        {names.length > 0 && (
          <section aria-label={t("Changed pages")}>
            <h3 className="mb-1 font-medium text-fg">
              {names.length === 1
                ? t("1 changed page")
                : t("{{count}} changed pages", { count: names.length })}
            </h3>
            <ul className="max-h-48 list-disc overflow-y-auto pl-5 text-fg-muted">
              {names.map((name, index) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: titles may repeat.
                <li key={index}>{name}</li>
              ))}
            </ul>
          </section>
        )}
        {q.files.length > 0 && (
          <section aria-label={t("Files not sent")}>
            <h3 className="mb-1 font-medium text-fg">
              {q.files.length === 1
                ? t("1 file not sent yet")
                : t("{{count}} files not sent yet", { count: q.files.length })}
            </h3>
            <ul className="max-h-32 list-disc overflow-y-auto pl-5 text-fg-muted">
              {q.files.map((name, index) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: names may repeat.
                <li key={index}>{name}</li>
              ))}
            </ul>
          </section>
        )}
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            onClick={() => {
              download(lostChangesMarkdown(q.lost, q.files, q.trees));
              setSaved(true);
            }}
          >
            {t("Download (Markdown)")}
          </Button>
          <Button variant="primary" onClick={q.done}>
            {saved ? t("Continue") : t("Continue without downloading")}
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
