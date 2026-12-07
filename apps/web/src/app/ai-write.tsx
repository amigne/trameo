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
import { Check, RotateCcw, Sparkles, Square, X } from "lucide-react";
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

export interface Proposal {
  /** The request it comes from: a later request replaces it. */
  run: number;
  /** An image to generate rather than text. */
  image: boolean;
  status: "writing" | "ready" | "failed";
  markdown: string;
  blocks: unknown[] | null;
  /** Why it failed: a provider error, `stopped`, or `insert_failed`. */
  reason: string | null;
  model: string;
}

/** A proposal being written for a page, with what stops and forgets it. */
export function useWriter() {
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const controller = useRef<AbortController | null>(null);
  const runs = useRef(0);
  const queryClient = useQueryClient();

  useEffect(() => () => controller.current?.abort(), []);

  const start = useCallback(
    async (request: ProposalRequest) => {
      controller.current?.abort();
      const current = new AbortController();
      controller.current = current;
      runs.current += 1;
      const run = runs.current;
      setProposal({
        run,
        image: request.path === "/api/v1/ai/image",
        status: "writing",
        markdown: "",
        blocks: null,
        reason: null,
        model: request.body.model ?? "",
      });
      // React runs these updates later: they test the request of the proposal itself.
      const update = (change: (p: Proposal) => Proposal) =>
        setProposal((p) => (p && p.run === run ? change(p) : p));
      try {
        const emit = (event: ChatEvent) => {
          if (event.kind === "meta") update((p) => ({ ...p, model: event.model }));
          else if (event.kind === "delta")
            update((p) => ({ ...p, markdown: p.markdown + event.text }));
          else if (event.kind === "error") {
            update((p) => ({ ...p, status: "failed", reason: event.reason }));
          } else {
            update((p) => ({ ...p, status: "ready", blocks: event.blocks ?? [] }));
          }
        };
        if (request.path === "/api/v1/ai/edit") {
          await streamAi(request.path, request.body, current.signal, emit);
        } else if (request.path === "/api/v1/ai/image") {
          await streamAi(request.path, request.body, current.signal, emit);
        } else {
          await streamAi(request.path, request.body, current.signal, emit);
        }
      } catch (error) {
        const stopped = error instanceof DOMException && error.name === "AbortError";
        update((p) => ({ ...p, status: "failed", reason: stopped ? "stopped" : "unreachable" }));
      } finally {
        // A stream that ended without `done` nor `error` (connection cut).
        update((p) =>
          p.status === "writing" ? { ...p, status: "failed", reason: "unreachable" } : p,
        );
        if (controller.current === current) controller.current = null;
        // What is left of the quotas changed.
        void queryClient.invalidateQueries({ queryKey: ["ai"] });
      }
    },
    [queryClient],
  );

  const stop = useCallback(() => controller.current?.abort(), []);
  const clear = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
    setProposal(null);
  }, []);
  const fail = useCallback(
    (reason: string) => setProposal((p) => (p ? { ...p, status: "failed", reason } : p)),
    [],
  );
  return { proposal, start, stop, clear, fail };
}

/**
 * Inserts the blocks of an accepted proposal as one transaction of the editor: they replace
 * an empty page, or go at its end if someone wrote meanwhile. False: blocks this editor
 * cannot show (nothing is changed).
 */
export function insertBlocks(editor: Editor, blocks: unknown[]): boolean {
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
  const tr = editor.isEmpty
    ? state.tr.replaceWith(0, state.doc.content.size, content)
    : state.tr.insert(state.doc.content.size, content);
  editor.view.dispatch(tr.scrollIntoView());
  editor.commands.focus(editor.isEmpty ? "start" : "end");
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
  const sent = context ? pages : [];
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
              {context && !user.preferences.ai_confirm && <ContextLine pages={pages} />}
            </div>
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
}: {
  proposal: Proposal;
  onAccept: () => void;
  onReject: () => void;
  onStop: () => void;
  /** Its text changed meanwhile: it can no longer be accepted. */
  outdated?: boolean;
  /** Its text was deleted. */
  lost?: boolean;
  /** Asks again on the current text. */
  onRetry?: (() => void) | undefined;
}) {
  const acceptable = proposal.status === "ready" && !outdated && !lost;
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
      </div>
      {proposal.image ? (
        <ImagePreview proposal={proposal} />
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
      <div className="flex items-center gap-2">
        {proposal.status === "writing" ? (
          <Button size="sm" className="gap-1.5" onClick={onStop}>
            <Square className="size-3.5" />
            {t("Stop")}
          </Button>
        ) : (
          <>
            {acceptable && (
              <Button size="sm" variant="primary" className="gap-1.5" onClick={onAccept}>
                <Check className="size-3.5" />
                {t("Accept")}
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
              {proposal.status === "ready" ? t("Reject") : t("Close")}
            </Button>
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
