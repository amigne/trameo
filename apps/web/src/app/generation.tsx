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
import { type LocalDocument, ProbeRefused, probeLocalDocuments } from "@trameo/sync/probe";
import { Button, Dialog } from "@trameo/ui";
import { DATABASE_KIND, readTree, type TreeSnapshot } from "@trameo/workspace";
import { useState, useSyncExternalStore } from "react";
import * as Y from "yjs";
import { registry } from "../modules.ts";
import { keysToStartOver, USER_KEY } from "./account-keys.ts";
import { api } from "./api.ts";
import { pendingFileNames, startFiles, stopFiles } from "./files.ts";
import { t } from "./i18n.ts";
import { native, syncTicket } from "./native.ts";
import { connectSync, stopSync, syncUrl } from "./sync.ts";
import { hasEnded } from "./unsent.ts";
import { pageLabel } from "./workspace.tsx";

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

/** The account whose copies this device holds, as other tabs left it. */
function deviceAccount(): string | null {
  try {
    const user = JSON.parse(localStorage.getItem(USER_KEY) ?? "null") as { id?: unknown } | null;
    return typeof user?.id === "string" ? user.id : null;
  } catch {
    return null;
  }
}

let checking: string | null = null;
/**
 * Counts the checks of local copies. Each step of a check first looks whether it is still
 * the last one: it ends when another starts, or when its account leaves (#1058).
 */
let checks = 0;

/** Sync stopped (sign-out, other account): the next start checks again. */
export function forgetGenerationCheck(): void {
  checking = null;
  checks += 1;
  if (shown) show(null);
}

// The account signed out, or changed, in another tab during a check: this tab, whose sync is
// stopped, would not learn it by itself (#1058).
window.addEventListener("storage", (event) => {
  if (!shown || !checking) return;
  if (event.key !== null && event.key !== USER_KEY && !hasEnded()) return;
  if (!hasEnded() && deviceAccount() === checking) return;
  forgetGenerationCheck();
  location.reload();
});

/**
 * Starts sync and the file queue for an account once the generation of its local copies is
 * checked. Offline, it connects with the stored one: the server refuses it later if needed.
 */
export async function startWithGeneration(account: string): Promise<void> {
  if (checking === account) return;
  forgetGenerationCheck();
  checking = account;
  const mine = checks;
  const current = await currentGeneration();
  if (mine !== checks) return;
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
    if (mine !== checks) return;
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

/** Longest wait before the local copies are compared again. */
const MAX_PROBE_WAIT_MS = 60_000;

/**
 * The local copies compared with the server, tried again after a pause as long as it cannot
 * answer: a server that gave no ticket made the page reload in a loop (#1000). Null when the
 * account left meanwhile.
 */
async function probe(
  account: string,
  generation: string,
  left: () => boolean,
): Promise<LocalDocument[] | null> {
  for (let wait = 2000; ; wait = Math.min(wait * 2, MAX_PROBE_WAIT_MS)) {
    try {
      const docs = await probeLocalDocuments({
        url: syncUrl(),
        generation,
        account,
        // As the sync does: without it, a native client was refused and reloaded forever (#960).
        ...(native ? { ticket: syncTicket } : {}),
      });
      return left() ? null : docs;
    } catch (error) {
      if (left()) return null;
      if (error instanceof ProbeRefused) throw error;
      console.warn("local copies not compared with the server", error);
    }
    await new Promise((resolve) => setTimeout(resolve, wait));
    if (left()) return null;
  }
}

/**
 * One tab at a time erases the local copies (#1048). Without the locks of the browser (page
 * served over HTTP), the tabs only see what the others have finished.
 */
function alone(account: string, erase: () => Promise<void>): Promise<void> {
  const locks = typeof navigator === "undefined" ? undefined : navigator.locks;
  return locks ? locks.request(`trameo.start-over.${account}`, erase) : erase();
}

/**
 * Local copies of another generation: offer what the server lacks, then start over. Another
 * tab may do it first: the local copies are then its own, and must not be erased.
 */
async function startOver(account: string, generation: string): Promise<void> {
  stopSync();
  stopFiles();
  checks += 1;
  const mine = checks;
  const left = () => mine !== checks;
  const done = () => stored(account) === generation;
  let docs: LocalDocument[] | null;
  // What is typed from now on would be stored nowhere (#1049).
  show("checking");
  try {
    docs = await probe(account, generation, left);
  } catch {
    // Session gone or another restore meanwhile: the next start checks again.
    location.reload();
    return;
  }
  if (docs === null) return;
  if (done()) {
    location.reload();
    return;
  }
  const lost = docs.filter((d) => d.missing);
  const files = await pendingFileNames(account);
  if (left()) return;
  if (lost.length > 0 || files.length > 0) {
    await ask({ lost, files, trees: trees(docs) });
  }
  try {
    await alone(account, async () => {
      if (left() || done()) return;
      await clearLocalDocuments(account);
      try {
        const keys = Object.keys(localStorage);
        for (const k of keysToStartOver(keys, account, deviceAccount())) {
          localStorage.removeItem(k);
        }
      } catch {
        // idem
      }
      store(account, generation);
    });
  } catch (error) {
    // The copies are still there: the generation is not stored, the next start checks again.
    console.warn("local copies not erased", error);
  }
  if (!left()) location.reload();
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
function lostChangesMarkdown(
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

/** What the window shows: nothing, the check in progress, or its result. */
let shown: Question | "checking" | null = null;
const listeners = new Set<() => void>();

function show(next: typeof shown): void {
  shown = next;
  for (const listener of listeners) listener();
}

function ask(q: Omit<Question, "done">): Promise<void> {
  return new Promise((resolve) => {
    show({
      ...q,
      done: () => {
        // The window stays until the reload: the page must not be edited meanwhile.
        show("checking");
        resolve();
      },
    });
  });
}

function download(text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/markdown;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = `trameo-changes-${new Date().toISOString().slice(0, 10)}.md`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/**
 * The window shown while the local copies are checked, then when they hold changes the
 * restored instance lacks. It cannot be closed: the page is not saved under it.
 */
export function GenerationDialog() {
  const q = useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => shown,
  );
  const [saved, setSaved] = useState(false);
  if (!q) return null;
  const result = q === "checking" ? null : q;
  const names = result?.lost.map((doc) => describe(doc, result.trees).title) ?? [];
  const files = result?.files ?? [];
  return (
    <Dialog
      open
      onOpenChange={() => {}}
      closable={false}
      title={t("The instance was restored")}
      description={
        result
          ? t(
              "This device holds changes missing from the restored backup. They will not be sent again: download them if you want to keep them.",
            )
          : t(
              "Trameo is checking the pages kept on this device. This may take a moment, or last until the server answers.",
            )
      }
    >
      {/* One region from the check to its result: screen readers announce the list. */}
      <div role="status" className="flex flex-col gap-3">
        {!result && <p className="text-fg-muted">{t("Checking…")}</p>}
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
        {files.length > 0 && (
          <section aria-label={t("Files not sent")}>
            <h3 className="mb-1 font-medium text-fg">
              {files.length === 1
                ? t("1 file not sent yet")
                : t("{{count}} files not sent yet", { count: files.length })}
            </h3>
            <ul className="max-h-32 list-disc overflow-y-auto pl-5 text-fg-muted">
              {files.map((name, index) => (
                // biome-ignore lint/suspicious/noArrayIndexKey: names may repeat.
                <li key={index}>{name}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
      {result && (
        <div className="mt-3 flex flex-wrap justify-end gap-2">
          <Button
            onClick={() => {
              download(lostChangesMarkdown(result.lost, result.files, result.trees));
              setSaved(true);
            }}
          >
            {t("Download (Markdown)")}
          </Button>
          <Button variant="primary" onClick={result.done}>
            {saved ? t("Continue") : t("Continue without downloading")}
          </Button>
        </div>
      )}
    </Dialog>
  );
}
