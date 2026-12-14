/**
 * Writing a page with the assistant (ADR 0032, #78). The answer streams as Markdown and is
 * shown below the page as a proposal, never written to the page: **Accept** inserts its
 * blocks as one transaction of the person's editor (an ordinary edit of theirs, which
 * they can undo); **Reject** drops it. The proposal is lost if the page is closed.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import type { Editor } from "@trameo/editor";
import { Button, cn, Dialog } from "@trameo/ui";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  RotateCcw,
  Send,
  Sparkles,
  Square,
  X,
} from "lucide-react";
import { type FormEvent, useCallback, useEffect, useRef, useState } from "react";
import {
  ContextLine,
  KeyPicker,
  PageList,
  pickKey,
  readChoice,
  saveChoice,
  streamAi,
  unavailableText,
} from "./ai.tsx";
import { DatabasePreview } from "./ai-database.tsx";
import { Markdown } from "./ai-markdown.tsx";
import type { ChatEvent } from "./ai-stream.ts";
import { api } from "./api.ts";
import { reasonText } from "./errors.ts";
import { serverUrl } from "./files.ts";
import { t } from "./i18n.ts";
import { useUser } from "./session.tsx";
import { useConnectionStatus } from "./sync.ts";

type WriteStatus = Schemas["WriteStatusOut"];

const MAX_PROMPT = 20000;

export function useWriteStatus(workspaceId: string | null, pageId: string, enabled = true) {
  return useQuery({
    queryKey: ["ai", "write", workspaceId, pageId],
    enabled: enabled && workspaceId !== null,
    queryFn: async (): Promise<WriteStatus | null> => {
      const { data, error } = await api.GET("/api/v1/ai/write", {
        params: { query: { workspace_id: workspaceId ?? "", page_id: pageId } },
      });
      // A page just created reaches the server a moment later: asked again below.
      if (error && (error as { code?: string }).code === "page_not_found") {
        throw new Error("page_not_found");
      }
      return data ?? null;
    },
    staleTime: 30_000,
    retry: (count, error) => error.message === "page_not_found" && count < 20,
    retryDelay: 500,
  });
}

/** What a proposal is asked from: a page to write, or text to edit. */
export type ProposalRequest =
  | { path: "/api/v1/ai/write"; body: Schemas["WriteIn"] }
  | { path: "/api/v1/ai/edit"; body: Schemas["EditIn"] }
  | { path: "/api/v1/ai/image"; body: Schemas["ImageIn"] };

type DatabaseSpec = Schemas["DatabaseSpec"];

/** A version of a proposal, once fully written. */
export interface ProposalVersion {
  markdown: string;
  blocks: unknown[];
  /** A database to create instead of blocks (#278). */
  database: DatabaseSpec | null;
  model: string;
}

export interface Proposal {
  /** The request it comes from: a later request replaces it. */
  run: number;
  /** An image to generate rather than text. */
  image: boolean;
  status: "writing" | "ready" | "failed";
  /** What is shown: the version being written, or the version browsed to. */
  markdown: string;
  blocks: unknown[] | null;
  database: DatabaseSpec | null;
  /** Why the last request failed: a provider error, `stopped`, or `insert_failed`. */
  reason: string | null;
  model: string;
  /** The versions written so far, oldest first. */
  versions: ProposalVersion[];
  /** The remark asked on each version but the last. */
  remarks: string[];
  /** The version shown, when not writing. */
  shown: number;
  /** The template of the location the page was written from (ADR 0033): its attributes
   * are given to the page on accepting. */
  template: string | null;
  /** An answer of the chat to insert (#132): it cannot be refined, and goes where the
   * caret was. */
  fromChat: boolean;
}

/** A proposal being written for a page, with what refines, stops and forgets it. */
export function useWriter() {
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const current = useRef<Proposal | null>(null);
  current.current = proposal;
  const base = useRef<ProposalRequest | null>(null);
  const controller = useRef<AbortController | null>(null);
  const runs = useRef(0);
  const queryClient = useQueryClient();

  useEffect(() => () => controller.current?.abort(), []);

  /** Streams a version: the first one of a new proposal, or one asked with a remark. */
  const stream = useCallback(
    async (request: ProposalRequest, remark: string | null) => {
      controller.current?.abort();
      const aborter = new AbortController();
      controller.current = aborter;
      const previous = remark === null ? null : current.current;
      runs.current += 1;
      const run = runs.current;
      setProposal({
        run,
        image: request.path === "/api/v1/ai/image",
        status: "writing",
        markdown: "",
        blocks: null,
        database: null,
        reason: null,
        model: request.body.model ?? "",
        versions: previous?.versions ?? [],
        remarks: previous?.remarks ?? [],
        shown: previous?.shown ?? 0,
        template: previous?.template ?? null,
        fromChat: false,
      });
      // React runs these updates later: they test the request of the proposal itself.
      const update = (change: (p: Proposal) => Proposal) =>
        setProposal((p) => (p && p.run === run ? change(p) : p));
      // A failed request leaves the versions already written as they were.
      const failed = (p: Proposal, reason: string): Proposal => {
        const shown = p.versions[p.shown];
        return shown
          ? { ...p, ...shown, status: "failed", reason }
          : { ...p, status: "failed", reason };
      };
      try {
        const emit = (event: ChatEvent) => {
          if (event.kind === "meta")
            update((p) => ({ ...p, model: event.model, template: event.template?.id ?? null }));
          else if (event.kind === "delta")
            update((p) => ({ ...p, markdown: p.markdown + event.text }));
          else if (event.kind === "error") update((p) => failed(p, event.reason));
          else if (event.kind === "done")
            update((p) => {
              const version = {
                markdown: p.markdown,
                blocks: event.blocks ?? [],
                database: event.database ?? null,
                model: p.model,
              };
              const versions = [...p.versions, version];
              return {
                ...p,
                ...version,
                status: "ready",
                versions,
                remarks: remark === null ? p.remarks : [...p.remarks, remark],
                shown: versions.length - 1,
              };
            });
        };
        if (request.path === "/api/v1/ai/edit") {
          await streamAi(request.path, request.body, aborter.signal, emit);
        } else if (request.path === "/api/v1/ai/image") {
          await streamAi(request.path, request.body, aborter.signal, emit);
        } else {
          await streamAi(request.path, request.body, aborter.signal, emit);
        }
      } catch (error) {
        const stopped = error instanceof DOMException && error.name === "AbortError";
        update((p) => failed(p, stopped ? "stopped" : "unreachable"));
      } finally {
        // A stream that ended without `done` nor `error` (connection cut).
        update((p) => (p.status === "writing" ? failed(p, "unreachable") : p));
        if (controller.current === aborter) controller.current = null;
        // What is left of the quotas changed.
        void queryClient.invalidateQueries({ queryKey: ["ai"] });
      }
    },
    [queryClient],
  );

  const start = useCallback(
    (request: ProposalRequest) => {
      base.current = request;
      return stream(request, null);
    },
    [stream],
  );

  /** Asks for a new version from the last one, sending the whole exchange. */
  const refine = useCallback(
    (remark: string) => {
      const request = base.current;
      const p = current.current;
      if (!request || request.path === "/api/v1/ai/image" || !p || p.status === "writing") return;
      if (p.versions.length === 0) return;
      const turns = p.versions.map((version, index) => ({
        proposal: version.markdown,
        remark: p.remarks[index] ?? remark,
      }));
      const next = { ...request, body: { ...request.body, turns } } as ProposalRequest;
      void stream(next, remark);
    },
    [stream],
  );

  /** Shows another version. */
  const show = useCallback((index: number) => {
    setProposal((p) => {
      const version = p?.versions[index];
      if (!p || !version || p.status === "writing") return p;
      return { ...p, ...version, shown: index };
    });
  }, []);

  const stop = useCallback(() => controller.current?.abort(), []);
  const clear = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
    base.current = null;
    setProposal(null);
  }, []);
  const fail = useCallback(
    (reason: string) => setProposal((p) => (p ? { ...p, status: "failed", reason } : p)),
    [],
  );
  /** Shows an answer of the chat, already turned into blocks or a database, as a ready
   * proposal. */
  const offer = useCallback(
    (markdown: string, blocks: unknown[], database: DatabaseSpec | null, model: string) => {
      controller.current?.abort();
      controller.current = null;
      base.current = null;
      runs.current += 1;
      const version = { markdown, blocks, database, model };
      setProposal({
        run: runs.current,
        image: false,
        status: "ready",
        ...version,
        reason: null,
        versions: [version],
        remarks: [],
        shown: 0,
        template: null,
        fromChat: true,
      });
    },
    [],
  );
  return { proposal, start, refine, show, stop, clear, fail, offer };
}

/**
 * Inserts the blocks of an accepted proposal as one transaction of the editor: they replace
 * an empty page, or go after the top-level block at `at` (where the caret was), else at
 * its end. False: blocks this editor cannot show (nothing is changed).
 */
export function insertBlocks(editor: Editor, blocks: unknown[], at: number | null = null): boolean {
  let content: ReturnType<Editor["schema"]["nodeFromJSON"]>["content"];
  try {
    const doc = editor.schema.nodeFromJSON({ type: "doc", content: blocks });
    doc.check();
    content = doc.content;
  } catch {
    return false;
  }
  if (editor.isDestroyed || !editor.isEditable) return false;
  const { state } = editor;
  const size = state.doc.content.size;
  if (editor.isEmpty) {
    editor.view.dispatch(state.tr.replaceWith(0, size, content).scrollIntoView());
    editor.commands.focus("start");
    return true;
  }
  let where = size;
  if (at !== null) {
    const $at = state.doc.resolve(Math.max(0, Math.min(at, size)));
    where = $at.depth >= 1 ? $at.after(1) : $at.pos;
  }
  const tr = state.tr.insert(where, content);
  editor.view.dispatch(tr.scrollIntoView());
  editor.commands.focus(where + content.size);
  return true;
}

/** The prompt of a page to write, with the context and the key. */
export function WriteDialog({
  open,
  onOpenChange,
  workspaceId,
  pageId,
  onStart,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  workspaceId: string;
  pageId: string;
  onStart: (body: Schemas["WriteIn"]) => void;
}) {
  const user = useUser();
  const connection = useConnectionStatus();
  const online = connection === "online" || connection === "connecting";
  const status = useWriteStatus(workspaceId, pageId, open && online);
  const [prompt, setPrompt] = useState("");
  const [context, setContext] = useState(true);
  const [choice, setChoice] = useState(readChoice);

  const keys = status.data?.keys ?? [];
  const { key, model } = pickKey(keys, choice);
  const pages = status.data?.pages ?? [];
  const template = status.data?.template ?? null;
  const sent = [...(context ? pages : []), ...(template ? [template] : [])];
  const available = online && status.data?.available === true;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const text = prompt.trim();
    if (!text || !key || !model) return;
    onStart({
      workspace_id: workspaceId,
      page_id: pageId,
      prompt: text,
      key_id: key.id,
      model,
      context: context && pages.length > 0,
    });
    setPrompt("");
    onOpenChange(false);
  };

  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("Write this page with the assistant")}
      description={t(
        "Describe the page: an outline, a draft, a summary… Nothing is written until you accept it.",
      )}
    >
      {!online ? (
        <p className="text-fg-muted">{t("The assistant needs the network.")}</p>
      ) : status.isLoading ? (
        <p className="text-fg-faint">{t("Loading…")}</p>
      ) : !available ? (
        <p className="text-fg-muted">{unavailableText(status.data?.reason ?? "no_key")}</p>
      ) : (
        <form onSubmit={submit} className="flex flex-col gap-3">
          <textarea
            value={prompt}
            onChange={(event) => setPrompt(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
                event.currentTarget.form?.requestSubmit();
              }
            }}
            rows={5}
            maxLength={MAX_PROMPT}
            autoFocus
            aria-label={t("What the page should contain")}
            placeholder={t("A packing list for the trip, the outline of a report…")}
            className="w-full resize-y rounded-md border border-border bg-bg px-2.5 py-2 text-[13px] outline-none focus:border-accent"
          />
          {pages.length > 0 && (
            <div className="flex flex-col gap-1">
              <label className="flex items-center gap-2 text-[13px]">
                <input
                  type="checkbox"
                  checked={context}
                  onChange={(event) => setContext(event.target.checked)}
                />
                {t("Use the parent page and its subpages")}
              </label>
              {context && !user.preferences.ai_confirm && (
                <ContextLine pages={pages} template={template} />
              )}
            </div>
          )}
          {template && (
            <p className="text-[12px] text-fg-muted">
              {t("The page follows the template “{{template}}” of this location.", {
                template: template.title,
              })}
            </p>
          )}
          {user.preferences.ai_confirm && (
            <div className="flex flex-col gap-2 rounded-md border border-border p-2">
              <p className="text-[12px] text-fg-muted">
                {t("The request and these pages go to {{provider}} ({{model}}).", {
                  provider: key?.label ?? "",
                  model: model ?? "",
                })}
              </p>
              <PageList pages={sent} />
            </div>
          )}
          <div className="flex items-center gap-2">
            <KeyPicker
              keys={keys}
              keyId={key?.id ?? null}
              model={model}
              onChange={(next) => {
                setChoice(next);
                saveChoice(next);
              }}
            />
            <Button
              type="button"
              variant="ghost"
              className="ml-auto"
              onClick={() => onOpenChange(false)}
            >
              {t("Cancel")}
            </Button>
            <Button
              type="submit"
              variant="primary"
              className="gap-1.5"
              disabled={!prompt.trim() || !model}
            >
              <Sparkles className="size-3.5" />
              {t("Write")}
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}

/** The invitation to write an empty page with the assistant, when it can be used here. */
export function WriteStarter({
  workspaceId,
  pageId,
  onWrite,
}: {
  workspaceId: string;
  pageId: string;
  onWrite: () => void;
}) {
  const connection = useConnectionStatus();
  const online = connection === "online" || connection === "connecting";
  const status = useWriteStatus(workspaceId, pageId, online);
  if (!online || status.data?.available !== true) return null;
  return (
    <div className="mt-4 print:hidden">
      <button
        type="button"
        className="inline-flex h-7 items-center gap-1.5 rounded-md border border-border px-2 text-[13px] text-fg-muted hover:bg-bg-hover"
        onClick={onWrite}
      >
        <Sparkles className="size-3.5 text-fg-faint" aria-hidden />
        {t("Write with the assistant…")}
      </button>
    </div>
  );
}

/** A proposal below the page, highlighted, with its choices. */
export function ProposalView({
  proposal,
  onAccept,
  onReject,
  onStop,
  outdated = false,
  lost = false,
  onRetry,
  onRefine,
  onShow,
}: {
  proposal: Proposal;
  onAccept: () => void | Promise<void>;
  onReject: () => void;
  onStop: () => void;
  /** Its text changed meanwhile: it can no longer be accepted. */
  outdated?: boolean;
  /** Its text was deleted. */
  lost?: boolean;
  /** Asks again on the current text. */
  onRetry?: (() => void) | undefined;
  /** Asks for a new version with a remark. */
  onRefine?: ((remark: string) => void) | undefined;
  /** Shows another version. */
  onShow?: ((index: number) => void) | undefined;
}) {
  const writing = proposal.status === "writing";
  const usable = !writing && !outdated && !lost && proposal.reason !== "insert_failed";
  const acceptable = usable && proposal.blocks !== null;
  const refinable = usable && onRefine !== undefined && proposal.versions.length > 0;
  const count = proposal.versions.length;
  const [remark, setRemark] = useState("");
  const send = (event?: FormEvent) => {
    event?.preventDefault();
    const text = remark.trim();
    if (!text || !onRefine) return;
    onRefine(text);
    setRemark("");
  };
  const box = useRef<HTMLElement | null>(null);
  useEffect(() => {
    box.current?.scrollIntoView({ block: "nearest" });
  });
  return (
    <section
      ref={box}
      aria-label={t("Proposal of the assistant")}
      aria-busy={proposal.status === "writing"}
      className="mt-4 flex flex-col gap-3 rounded-lg border border-accent/40 bg-accent-subtle/60 p-4 print:hidden"
    >
      <div className="flex items-center gap-2 text-[12px] text-fg-muted">
        <Sparkles className="size-3.5" aria-hidden />
        <span className="font-medium">{t("Proposal of the assistant")}</span>
        {proposal.model && <span className="truncate text-fg-faint">· {proposal.model}</span>}
        {count > 1 && onShow && (
          <span className="ml-auto flex shrink-0 items-center gap-0.5">
            <button
              type="button"
              className="rounded p-0.5 hover:bg-bg-hover disabled:opacity-40 disabled:hover:bg-transparent"
              aria-label={t("Previous version")}
              disabled={writing || proposal.shown === 0}
              onClick={() => onShow(proposal.shown - 1)}
            >
              <ChevronLeft className="size-3.5" />
            </button>
            <span className="tabular-nums">
              {writing ? `${count + 1}/${count + 1}` : `${proposal.shown + 1}/${count}`}
            </span>
            <button
              type="button"
              className="rounded p-0.5 hover:bg-bg-hover disabled:opacity-40 disabled:hover:bg-transparent"
              aria-label={t("Next version")}
              disabled={writing || proposal.shown === count - 1}
              onClick={() => onShow(proposal.shown + 1)}
            >
              <ChevronRight className="size-3.5" />
            </button>
          </span>
        )}
      </div>
      {proposal.image ? (
        <ImagePreview proposal={proposal} />
      ) : proposal.database && proposal.status !== "writing" ? (
        <DatabasePreview spec={proposal.database} />
      ) : proposal.markdown ? (
        <div className="trameo-proposal text-fg">
          <Markdown source={proposal.markdown} />
        </div>
      ) : proposal.status === "writing" ? (
        <p className="animate-pulse text-[13px] text-fg-faint">{t("Writing…")}</p>
      ) : null}
      {(outdated || lost) && proposal.status !== "writing" && (
        <p className="text-[12px] text-warning">
          {lost
            ? t("The text of this proposal was deleted meanwhile.")
            : t("The text changed meanwhile: this proposal can no longer be accepted.")}
        </p>
      )}
      {proposal.status === "failed" && proposal.reason && (
        <p
          className={cn(
            "text-[12px]",
            proposal.reason === "stopped" ? "text-fg-faint" : "text-danger",
          )}
        >
          {proposal.reason === "insert_failed"
            ? t("This proposal holds blocks this page cannot show: nothing was inserted.")
            : reasonText(proposal.reason)}
        </p>
      )}
      {refinable && (
        <form id={`trameo-refine-${proposal.run}`} onSubmit={send}>
          <textarea
            value={remark}
            onChange={(event) => setRemark(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
                event.preventDefault();
                send();
              }
            }}
            rows={2}
            maxLength={MAX_PROMPT}
            aria-label={t("Change to ask for")}
            placeholder={t("Ask for a change…")}
            className="w-full resize-y rounded-md border border-border bg-bg px-2.5 py-2 text-[13px] outline-none focus:border-accent"
          />
        </form>
      )}
      <div className="flex items-center gap-2">
        {writing ? (
          <Button size="sm" className="gap-1.5" onClick={onStop}>
            <Square className="size-3.5" />
            {t("Stop")}
          </Button>
        ) : (
          <>
            {acceptable && (
              <Button size="sm" variant="primary" className="gap-1.5" onClick={onAccept}>
                <Check className="size-3.5" />
                {proposal.database ? t("Create the database") : t("Accept")}
              </Button>
            )}
            {outdated && !lost && onRetry && (
              <Button size="sm" variant="primary" className="gap-1.5" onClick={onRetry}>
                <RotateCcw className="size-3.5" />
                {t("Ask again")}
              </Button>
            )}
            <Button size="sm" variant="ghost" className="gap-1.5" onClick={onReject}>
              <X className="size-3.5" />
              {proposal.blocks !== null ? t("Reject") : t("Close")}
            </Button>
            {refinable && (
              <Button
                type="submit"
                form={`trameo-refine-${proposal.run}`}
                size="sm"
                className="ml-auto gap-1.5"
                disabled={!remark.trim()}
              >
                <Send className="size-3.5" />
                {t("Ask for this change")}
              </Button>
            )}
          </>
        )}
      </div>
    </section>
  );
}

/** The image of a proposal, once the server has stored it; a placeholder meanwhile. */
function ImagePreview({ proposal }: { proposal: Proposal }) {
  const block = proposal.blocks?.[0] as
    | { type?: string; attrs?: { fileId?: string; alt?: string } }
    | undefined;
  const fileId = block?.type === "image" ? block.attrs?.fileId : undefined;
  if (fileId) {
    return (
      <img
        src={serverUrl(fileId)}
        alt={block?.attrs?.alt ?? ""}
        className="max-h-[420px] max-w-full self-start rounded-md border border-border object-contain"
      />
    );
  }
  if (proposal.status !== "writing") return null;
  return (
    <div className="flex aspect-[3/2] max-h-[240px] w-full max-w-[360px] animate-pulse items-center justify-center rounded-md border border-dashed border-accent/40 text-[13px] text-fg-faint">
      {t("Drawing the image…")}
    </div>
  );
}
