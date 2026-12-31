/**
 * Reading a page in another language (#1017, ADR 0063): a translation made by AI, shown in
 * place of the page for this person only. The page itself never changes: what is shown is a
 * document of its own, read only. Translations are kept by the server until the page
 * changes; when that happens while one is shown, the banner says so.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import {
  CONTENT_FIELD,
  type DatabaseHost,
  type DateHost,
  type FileHost,
  PageEditor,
  type PageHost,
  type PeopleHost,
} from "@trameo/editor";
import { currentFormats, useFormats } from "@trameo/i18n";
import { Button, cn, Dialog, Field, Select } from "@trameo/ui";
import { FileText, Languages, RefreshCw } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import * as Y from "yjs";
import { registry } from "../modules.ts";
import { KeyPicker, streamAi, unavailableText, useKeyChoice } from "./ai.tsx";
import { api } from "./api.ts";
import { reasonText } from "./errors.ts";
import { base64Bytes } from "./history.tsx";
import { t } from "./i18n.ts";
import { pageLabel } from "./labels.ts";
import { useUser } from "./session.tsx";
import { useConnectionStatus, useDocument, useDocuments } from "./sync.ts";

export type Translation = Schemas["TranslationOut"];
type Status = Schemas["TranslationStatusOut"];

const LANGUAGE_KEY = "trameo.translation.language";
/** AI is off here: translating is not offered. */
const OFF = new Set<Status["reason"]>([
  "no_master_key",
  "instance_disabled",
  "workspace_disabled",
  "page_disabled",
]);

/** The names of the languages, in the reader's one, in alphabetical order. */
export function languageNames(codes: readonly string[], locale: string): [string, string][] {
  const names = new Intl.DisplayNames([locale], { type: "language" });
  return codes
    .map((code): [string, string] => [code, names.of(code) ?? code])
    .map(([code, name]): [string, string] => [
      code,
      name.charAt(0).toLocaleUpperCase(locale) + name.slice(1),
    ])
    .sort((a, b) => a[1].localeCompare(b[1], locale));
}

/** The language chosen last on this device, else the reader's one. */
export function firstLanguage(codes: readonly string[], locale: string): string {
  let saved: string | null = null;
  try {
    saved = localStorage.getItem(LANGUAGE_KEY);
  } catch {
    // No storage: the reader's language.
  }
  const wanted = [saved, locale, locale.split("-")[0] ?? ""];
  return wanted.find((code) => code !== null && codes.includes(code)) ?? "en";
}

function saveLanguage(code: string) {
  try {
    localStorage.setItem(LANGUAGE_KEY, code);
  } catch {
    // Kept for this time only.
  }
}

/** The synced blocks shown by a content: their changes are changes of the page. */
export function syncedIds(doc: Y.Doc | null): string[] {
  const found = new Set<string>();
  const walk = (parent: Y.XmlFragment | Y.XmlElement) => {
    for (const node of parent.toArray()) {
      if (!(node instanceof Y.XmlElement)) continue;
      const id = node.nodeName === "syncedBlock" ? node.getAttribute("syncId") : null;
      if (typeof id === "string") found.add(id);
      walk(node);
    }
  };
  if (doc) walk(doc.getXmlFragment(CONTENT_FIELD));
  return [...found];
}

function translationQuery(workspaceId: string, pageId: string, language: string | null) {
  return {
    queryKey: ["ai", "translation", workspaceId, pageId, language],
    queryFn: async () =>
      (
        await api.GET("/api/v1/ai/translation", {
          params: { query: { workspace_id: workspaceId, page_id: pageId, language } },
        })
      ).data ?? null,
    retry: false,
  };
}

function useOnline(): boolean {
  const connection = useConnectionStatus();
  return connection === "online" || connection === "connecting";
}

/** Whether "Translate the page…" is offered. Offline it is, and says why it cannot be done. */
export function useTranslationOffered(workspaceId: string | null, pageId: string): boolean {
  const online = useOnline();
  const status = useQuery({
    ...translationQuery(workspaceId ?? "", pageId, null),
    enabled: online && workspaceId !== null,
    staleTime: 30_000,
  });
  return workspaceId !== null && !(status.data && OFF.has(status.data.reason));
}

/** The choice of a language, then the translation being made. */
export function TranslateDialog({
  workspaceId,
  pageId,
  open,
  language: asked,
  onOpenChange,
  onTranslated,
}: {
  workspaceId: string;
  pageId: string;
  open: boolean;
  /** To translate again: the language of the translation shown. */
  language: string | null;
  onOpenChange: (open: boolean) => void;
  onTranslated: (translation: Translation) => void;
}) {
  const online = useOnline();
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("Translate the page")}
      description={t("The translation is shown to you only. The page does not change.")}
    >
      {online ? (
        <TranslateForm
          workspaceId={workspaceId}
          pageId={pageId}
          asked={asked}
          onCancel={() => onOpenChange(false)}
          onTranslated={onTranslated}
        />
      ) : (
        <p className="text-fg-muted">{t("Translating a page needs the network.")}</p>
      )}
    </Dialog>
  );
}

function TranslateForm({
  workspaceId,
  pageId,
  asked,
  onCancel,
  onTranslated,
}: {
  workspaceId: string;
  pageId: string;
  asked: string | null;
  onCancel: () => void;
  onTranslated: (translation: Translation) => void;
}) {
  const user = useUser();
  const { locale } = useFormats();
  const [chosen, setChosen] = useState(asked);
  const base = useQuery({ ...translationQuery(workspaceId, pageId, null), staleTime: 30_000 });
  const codes = base.data?.languages ?? [];
  const language = chosen ?? (codes.length > 0 ? firstLanguage(codes, locale) : null);
  const status = useQuery({
    ...translationQuery(workspaceId, pageId, language),
    enabled: language !== null,
    staleTime: 0,
  });
  const keys = base.data?.keys ?? [];
  const { key, model, choose } = useKeyChoice(keys);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  const queryClient = useQueryClient();
  // Closing the window stops the translation.
  useEffect(() => () => controller.current?.abort(), []);
  const names = useMemo(() => languageNames(codes, locale), [codes, locale]);
  const ready = status.data?.ready ?? [];
  const existing = status.data?.translation ?? null;
  const reason = base.data?.reason ?? null;
  const working = progress !== null;

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!language || working) return;
    saveLanguage(language);
    if (existing) {
      onTranslated(existing);
      return;
    }
    if (!key || !model) return;
    const aborter = new AbortController();
    controller.current = aborter;
    setError(null);
    setProgress({ done: 0, total: 0 });
    let made: Translation | null = null;
    let failure: string | null = "unreachable";
    try {
      await streamAi(
        "/api/v1/ai/translation",
        { workspace_id: workspaceId, page_id: pageId, language, key_id: key.id, model },
        aborter.signal,
        (event) => {
          if (event.kind === "progress") setProgress({ done: event.done, total: event.total });
          else if (event.kind === "error") failure = event.reason;
          else if (event.kind === "done") made = event.translation ?? null;
        },
      );
    } catch {
      // Stopped, or the connection was cut.
    }
    if (controller.current === aborter) controller.current = null;
    void queryClient.invalidateQueries({ queryKey: ["ai"] });
    if (aborter.signal.aborted) return;
    setProgress(null);
    if (made) onTranslated(made);
    else setError(failure);
  };

  if (base.isPending) return <p className="text-fg-faint">{t("Loading…")}</p>;
  if (base.isError || !base.data)
    return (
      <p role="alert" className="text-danger">
        {reasonText("unreachable")}
      </p>
    );
  if (OFF.has(reason)) return <p className="text-fg-muted">{unavailableText(reason)}</p>;
  return (
    <form onSubmit={(event) => void submit(event)} className="flex flex-col gap-3">
      <Field label={t("Language")}>
        {(props) => (
          <Select
            {...props}
            value={language ?? ""}
            disabled={working}
            autoFocus
            onChange={(event) => {
              setChosen(event.target.value);
              setError(null);
            }}
          >
            {names.map(([code, name]) => (
              <option key={code} value={code}>
                {ready.includes(code) ? t("{{name}} (translated)", { name }) : name}
              </option>
            ))}
          </Select>
        )}
      </Field>
      {existing ? (
        <p className="text-[12px] text-fg-muted">
          {t("This page is already translated into this language: nothing is sent.")}
        </p>
      ) : reason !== null ? (
        <p className="text-fg-muted">{unavailableText(reason)}</p>
      ) : (
        <p className="flex items-center gap-1 text-[12px] text-fg-faint">
          <FileText className="size-3 shrink-0" aria-hidden />
          {user.preferences.ai_confirm
            ? t("Sends: the text of the page, to {{provider}} ({{model}})", {
                provider: key?.label ?? "",
                model: model ?? "",
              })
            : t("Sends: the text of the page")}
        </p>
      )}
      {working && (
        <div className="flex flex-col gap-1">
          <progress
            className="w-full accent-accent"
            aria-label={t("Translation")}
            {...(progress.total > 0 ? { value: progress.done, max: progress.total } : {})}
          />
          <p role="status" className="text-[12px] text-fg-muted">
            {t("Translating…")}
          </p>
        </div>
      )}
      {error && (
        <p role="alert" className="text-danger">
          {reasonText(error)}
        </p>
      )}
      <div className="flex items-center gap-2">
        {!existing && reason === null && !working && (
          <KeyPicker keys={keys} keyId={key?.id ?? null} model={model} onChange={choose} />
        )}
        <Button type="button" variant="ghost" className="ml-auto" onClick={onCancel}>
          {working ? t("Stop") : t("Cancel")}
        </Button>
        <Button
          type="submit"
          variant="primary"
          className="gap-1.5"
          disabled={working || status.isPending || (!existing && (reason !== null || !model))}
        >
          <Languages className="size-3.5" aria-hidden />
          {existing ? t("Show the translation") : t("Translate")}
        </Button>
      </div>
    </form>
  );
}

/** Whether the page still is what the translation was made from. */
function useExpired(workspaceId: string, pageId: string, shown: Translation, title: string) {
  const online = useOnline();
  const queryClient = useQueryClient();
  const query = translationQuery(workspaceId, pageId, shown.language);
  const status = useQuery({
    ...query,
    enabled: online,
    staleTime: 0,
    // What no document here tells: a template of rows, a value of another database.
    refetchInterval: 60_000,
  });
  const page = useDocument(pageId);
  const doc = page.document && page.loaded ? page.document.doc : null;
  const [synced, setSynced] = useState<string[]>([]);
  const { docs } = useDocuments(synced);
  const key = query.queryKey.join("|");
  // biome-ignore lint/correctness/useExhaustiveDependencies: `key` stands for the query.
  useEffect(() => {
    if (!doc) return;
    let timer = 0;
    const watch = () =>
      setSynced((ids) => {
        const next = syncedIds(doc);
        return next.join() === ids.join() ? ids : next;
      });
    const changed = () => {
      window.clearTimeout(timer);
      // Once the server has it.
      timer = window.setTimeout(() => {
        watch();
        void queryClient.invalidateQueries({ queryKey: query.queryKey });
      }, 1500);
    };
    watch();
    const watched = [doc, ...docs.values()];
    for (const one of watched) one.on("update", changed);
    return () => {
      window.clearTimeout(timer);
      for (const one of watched) one.off("update", changed);
    };
  }, [doc, docs, key, queryClient]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new title is a change of the page.
  useEffect(() => {
    const timer = window.setTimeout(
      () => void queryClient.invalidateQueries({ queryKey: query.queryKey }),
      1500,
    );
    return () => window.clearTimeout(timer);
  }, [title, key, queryClient]);
  return online && status.data !== undefined && !status.isError && status.data?.translation == null;
}

/** A translation in place of the page, read only. */
export function TranslatedPage({
  workspaceId,
  pageId,
  translation,
  title,
  icon,
  hosts,
  widthClass,
  onAgain,
  onClose,
}: {
  workspaceId: string;
  pageId: string;
  translation: Translation;
  /** The title and description of the page itself: a change of them expires the translation. */
  title: string;
  icon: ReactNode;
  hosts: {
    files: FileHost | null;
    pages: PageHost | null;
    people: PeopleHost | null;
    dates: DateHost | null;
    databases: DatabaseHost | null;
  };
  widthClass: string;
  onAgain: () => void;
  onClose: () => void;
}) {
  const expired = useExpired(workspaceId, pageId, translation, title);
  const doc = useMemo(() => {
    const next = new Y.Doc();
    Y.applyUpdate(next, base64Bytes(translation.content));
    return next;
  }, [translation]);
  useEffect(() => () => doc.destroy(), [doc]);
  const banner = useRef<HTMLElement>(null);
  // The window that asked for it is gone: the reader starts from what says what this is.
  // biome-ignore lint/correctness/useExhaustiveDependencies: for each translation shown.
  useEffect(() => banner.current?.focus({ preventScroll: true }), [translation]);
  const name =
    languageNames([translation.language], currentFormats().locale)[0]?.[1] ?? translation.language;
  const shownTitle = pageLabel(translation.title);
  return (
    <div className="flex min-h-full flex-col">
      <section
        ref={banner}
        tabIndex={-1}
        aria-label={t("Translation: {{language}}", { language: name })}
        className="sticky top-0 z-10 flex flex-wrap items-center gap-x-3 gap-y-1.5 border-b border-border bg-bg-subtle px-4 py-2 text-[12px] outline-none print:hidden"
      >
        <Languages className="size-4 shrink-0 text-fg-muted" aria-hidden />
        <div className="min-w-0 flex-1">
          <p className="font-medium text-fg">
            {t("Translation: {{language}}", { language: name })}
          </p>
          <p role="status" className="text-fg-muted">
            {expired
              ? t("The page has changed since this translation.")
              : t("Translated by AI: it may contain mistakes. The page itself did not change.")}
          </p>
        </div>
        <div className="flex items-center gap-1">
          {expired && (
            <Button size="sm" variant="primary" className="gap-1.5" onClick={onAgain}>
              <RefreshCw className="size-3.5" aria-hidden />
              {t("Translate again")}
            </Button>
          )}
          <Button size="sm" onClick={onClose}>
            {t("Show the original")}
          </Button>
        </div>
      </section>
      <article
        lang={translation.language}
        dir={translation.direction}
        className={cn("mx-auto w-full px-6 pt-10 pb-32 sm:px-12", widthClass)}
      >
        {icon}
        <h1 className="mb-4 text-[32px] font-bold tracking-tight">{shownTitle}</h1>
        {translation.description && (
          <p className="mb-4 whitespace-pre-wrap text-fg-muted">{translation.description}</p>
        )}
        <PageEditor
          key={`${translation.language} ${translation.created_at}`}
          doc={doc}
          registry={registry}
          editable={false}
          label={shownTitle}
          files={hosts.files}
          pages={hosts.pages}
          people={hosts.people}
          dates={hosts.dates}
          databases={hosts.databases}
        />
      </article>
    </div>
  );
}
