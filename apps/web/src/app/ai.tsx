/**
 * The assistant (ADR 0032): a side panel beside the page that answers with the current page
 * and its child pages as context, plus the passages of the workspace closest to the question
 * when semantic search is on (ADR 0033), listed as sources. Answers stream from the server;
 * the keys stay there.
 */
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import { currentFormats, dateTimeFormat, formatNumber } from "@trameo/i18n";
import {
  Button,
  cn,
  Dialog,
  Menu,
  MenuContent,
  MenuItem,
  MenuSeparator,
  MenuTrigger,
} from "@trameo/ui";
import {
  ChevronDown,
  FileText,
  History,
  Plus,
  Send,
  Sparkles,
  Square,
  TextCursorInput,
  Trash2,
  Wrench,
  X,
} from "lucide-react";
import { type FormEvent, type KeyboardEvent, useEffect, useRef, useState } from "react";
import { Markdown } from "./ai-markdown.tsx";
import {
  applyEvent,
  type ChatEvent,
  type ChatMessage,
  parseEvents,
  type ToolConfirm,
  type ToolState,
} from "./ai-stream.ts";
import { api } from "./api.ts";
import { reasonText, serverMessage } from "./errors.ts";
import { t } from "./i18n.ts";
import { navigateToPage, pagePath } from "./navigation.ts";
import { useUser } from "./session.tsx";
import { useConnectionStatus } from "./sync.ts";

type ChatStatus = Schemas["ChatStatusOut"];
type ChatKey = Schemas["ChatKeyOut"];

/** Posts a request whose answer streams as server-sent events (chat, writing). */
type StreamBodies = {
  "/api/v1/ai/chat": Schemas["ChatIn"];
  "/api/v1/ai/chat/confirm": Schemas["ConfirmIn"];
  "/api/v1/ai/write": Schemas["WriteIn"];
  "/api/v1/ai/edit": Schemas["EditIn"];
  "/api/v1/ai/image": Schemas["ImageIn"];
  "/api/v1/ai/translation": Schemas["TranslateIn"];
};

export async function streamAi<Path extends keyof StreamBodies>(
  path: Path,
  body: StreamBodies[Path],
  signal: AbortSignal,
  emit: (event: ChatEvent) => void,
): Promise<void> {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    credentials: "include",
    signal,
  });
  if (!response.ok || !response.body) {
    let reason = "request_refused";
    try {
      const error = await response.json();
      reason = serverMessage(error.code, error.params, null) ?? error.code ?? reason;
    } catch {
      // not JSON
    }
    emit({ kind: "error", reason });
    return;
  }
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer = parseEvents(buffer + value, emit);
  }
  parseEvents(`${buffer}\n\n`, emit);
}

const CHOICE_KEY = "trameo.ai.chat";

/** The key and model last chosen on this device: one choice for text, one for images. */
export function readChoice(
  feature: "text" | "image" = "text",
): { key: string; model: string } | null {
  try {
    const raw = localStorage.getItem(feature === "image" ? `${CHOICE_KEY}:image` : CHOICE_KEY);
    return raw ? (JSON.parse(raw) as { key: string; model: string }) : null;
  } catch {
    return null;
  }
}

export function saveChoice(
  choice: { key: string; model: string },
  feature: "text" | "image" = "text",
): void {
  try {
    localStorage.setItem(
      feature === "image" ? `${CHOICE_KEY}:image` : CHOICE_KEY,
      JSON.stringify(choice),
    );
  } catch {
    // storage unavailable: the default key is used next time
  }
}

/** When a used-up quota of a key starts again, in the reader's zone. */
function resetText(resetsAt: string): string {
  return dateTimeFormat(currentFormats(), { dateStyle: "medium", timeStyle: "short" }).format(
    new Date(resetsAt),
  );
}

/** An amount of money in the instance's currency (#76): "CHF 1.20", "1,20 €"… */
export function formatMoney(amount: number, currency: string): string {
  try {
    return formatNumber(amount, currentFormats(), {
      style: "currency",
      currency,
      maximumFractionDigits: amount !== 0 && Math.abs(amount) < 0.01 ? 4 : 2,
    });
  } catch {
    return `${formatNumber(amount, currentFormats())} ${currency}`;
  }
}

/** What is left of the quota of a key: "1,200 tokens left today", "CHF 0.40 left this
 * month", or when it starts again. */
function quotaText(key: ChatKey): string | null {
  const quota = key.quota;
  if (!quota) return null;
  if (key.exhausted) return t("quota used up until {{date}}", { date: resetText(quota.resets_at) });
  const parts: string[] = [];
  if (quota.left !== null) {
    const left = formatNumber(quota.left, currentFormats());
    parts.push(
      quota.period === "day"
        ? t("{{left}} tokens left today", { left })
        : quota.period === "week"
          ? t("{{left}} tokens left this week", { left })
          : t("{{left}} tokens left this month", { left }),
    );
  }
  if (quota.amount_left !== null && quota.amount_left !== undefined) {
    const left = formatMoney(quota.amount_left, quota.currency ?? "USD");
    parts.push(
      quota.period === "day"
        ? t("{{left}} left today", { left })
        : quota.period === "week"
          ? t("{{left}} left this week", { left })
          : t("{{left}} left this month", { left }),
    );
  }
  return parts.join(" · ") || null;
}

/**
 * The key and model of a request: those last chosen on this device, unless the quota of
 * that key is used up; then the first key with some left.
 */
export function pickKey(
  keys: ChatKey[],
  choice: { key: string; model: string } | null,
): { key: ChatKey | undefined; model: string | null } {
  const open = keys.filter((k) => !k.exhausted);
  const key =
    open.find((k) => k.id === choice?.key) ??
    open[0] ??
    keys.find((k) => k.id === choice?.key) ??
    keys[0];
  const model =
    key && choice?.key === key.id && key.models.some((m) => m.id === choice.model)
      ? choice.model
      : (key?.model ?? null);
  return { key, model };
}

/**
 * The key and model of the requests of a window (`pickKey`), and `choose` to take others,
 * remembered on this device (#569).
 */
export function useKeyChoice(keys: ChatKey[], feature: "text" | "image" = "text") {
  const [choice, setChoice] = useState(() => readChoice(feature));
  const choose = (next: { key: string; model: string }) => {
    setChoice(next);
    saveChoice(next, feature);
  };
  return { ...pickKey(keys, choice), choose };
}

function levelLabel(level: ChatKey["level"]): string {
  return level === "personal"
    ? t("Personal key")
    : level === "workspace"
      ? t("Workspace key")
      : t("Instance key");
}

function useChatStatus(workspaceId: string | null, pageId: string | null, enabled = true) {
  return useQuery({
    queryKey: ["ai", "chat", workspaceId, pageId],
    enabled: enabled && workspaceId !== null,
    queryFn: async (): Promise<ChatStatus | null> => {
      const { data } = await api.GET("/api/v1/ai/chat", {
        params: { query: { workspace_id: workspaceId ?? "", page_id: pageId } },
      });
      return data ?? null;
    },
    staleTime: 30_000,
    retry: false,
  });
}

export function unavailableText(reason: ChatStatus["reason"] | "read_only"): string {
  switch (reason) {
    case "no_master_key":
      return t("AI is not set up on this server.");
    case "instance_disabled":
      return t("An administrator turned AI off.");
    case "workspace_disabled":
      return t("AI is turned off in this workspace.");
    case "page_disabled":
      return t("AI is turned off for this page.");
    case "no_local_key":
      return t("Only local models may read this page, and none can be used here.");
    case "read_only":
      return t("Read only: your role in this workspace does not allow changing pages.");
    default:
      return t(
        "No AI key can be used here. Add your own key in My account, or ask the owner of the workspace or an administrator.",
      );
  }
}

/** The assistant panel beside a page. */
export function AssistantPanel({
  workspaceId,
  pageId,
  onClose,
  onInsert,
}: {
  workspaceId: string;
  pageId: string;
  onClose: () => void;
  /**
   * Shows an answer in the page as a proposal (#132), when the person may change the page;
   * resolves to an error message, or null.
   */
  onInsert?: ((markdown: string) => Promise<string | null>) | undefined;
}) {
  const user = useUser();
  const connection = useConnectionStatus();
  const online = connection === "online" || connection === "connecting";
  const status = useChatStatus(workspaceId, pageId, online);
  const queryClient = useQueryClient();
  const [conversation, setConversation] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [streaming, setStreaming] = useState<AbortController | null>(null);
  const [confirming, setConfirming] = useState<string | null>(null);
  const end = useRef<HTMLDivElement | null>(null);
  // The last conversation asked for: a slower answer for another one is left out (#921).
  const opening = useRef(0);

  const conversations = useQuery({
    queryKey: ["ai", "conversations", workspaceId],
    enabled: online,
    queryFn: async () =>
      (
        await api.GET("/api/v1/ai/conversations", {
          params: { query: { workspace_id: workspaceId } },
        })
      ).data ?? [],
    retry: false,
  });

  useEffect(() => () => streaming?.abort(), [streaming]);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  });

  const keys = status.data?.keys ?? [];
  const { key, model, choose } = useKeyChoice(keys);
  const pages = status.data?.pages ?? [];
  const semantic = status.data?.semantic === true;
  const template = status.data?.template ?? null;

  const openConversation = async (id: string | null) => {
    streaming?.abort();
    opening.current += 1;
    const mine = opening.current;
    setConversation(id);
    setMessages([]);
    if (!id) return;
    const { data } = await api.GET("/api/v1/ai/conversations/{conversation_id}", {
      params: { path: { conversation_id: id } },
    });
    if (!data || mine !== opening.current) return;
    setMessages(
      data.messages.map((m) => ({
        id: String(m.id),
        role: m.role,
        content: m.content,
        error: m.error,
      })),
    );
  };

  const removeConversation = async () => {
    if (!conversation) return;
    await api.DELETE("/api/v1/ai/conversations/{conversation_id}", {
      params: { path: { conversation_id: conversation } },
    });
    await openConversation(null);
    await queryClient.invalidateQueries({ queryKey: ["ai", "conversations", workspaceId] });
  };

  const send = async (question: string) => {
    if (!key || !model || streaming) return;
    const controller = new AbortController();
    setStreaming(controller);
    setDraft("");
    const answerId = `a${Date.now()}`;
    setMessages((list) => [
      ...list,
      { id: `q${Date.now()}`, role: "user", content: question },
      { id: answerId, role: "assistant", content: "", pending: true },
    ]);
    const update = (change: (message: ChatMessage) => ChatMessage) =>
      setMessages((list) => list.map((m) => (m.id === answerId ? change(m) : m)));
    try {
      await streamAi(
        "/api/v1/ai/chat",
        {
          workspace_id: workspaceId,
          page_id: pageId,
          conversation_id: conversation,
          message: question,
          key_id: key.id,
          model,
        },
        controller.signal,
        (event) => {
          if (event.kind === "meta") {
            setConversation(event.conversation_id ?? null);
            setMessages((list) =>
              list.map((m, i) =>
                i === list.length - 2
                  ? { ...m, pages: event.pages }
                  : m.id === answerId
                    ? { ...m, sources: event.sources ?? [] }
                    : m,
              ),
            );
          } else applyEvent(update, event);
        },
      );
    } catch (error) {
      const stopped = error instanceof DOMException && error.name === "AbortError";
      update((m) => ({ ...m, error: stopped ? "stopped" : "unreachable", pending: false }));
    } finally {
      update((m) => ({ ...m, pending: false }));
      setStreaming(null);
      void queryClient.invalidateQueries({ queryKey: ["ai", "conversations", workspaceId] });
      // What is left of the quotas changed.
      void queryClient.invalidateQueries({ queryKey: ["ai", "chat", workspaceId] });
    }
  };

  /** The person's answer to a tool waiting for confirmation: the answer goes on. */
  const answerTool = async (answerId: string, confirm: ToolConfirm, approve: boolean) => {
    if (!conversation || streaming) return;
    const controller = new AbortController();
    setStreaming(controller);
    const update = (change: (message: ChatMessage) => ChatMessage) =>
      setMessages((list) => list.map((m) => (m.id === answerId ? change(m) : m)));
    update((m) => ({ ...m, confirm: null, pending: true }));
    try {
      await streamAi(
        "/api/v1/ai/chat/confirm",
        {
          workspace_id: workspaceId,
          conversation_id: conversation,
          pending_id: confirm.pending_id,
          approve,
        },
        controller.signal,
        (event) => applyEvent(update, event),
      );
    } catch (error) {
      const stopped = error instanceof DOMException && error.name === "AbortError";
      update((m) => ({ ...m, error: stopped ? "stopped" : "unreachable", pending: false }));
    } finally {
      update((m) => ({ ...m, pending: false }));
      setStreaming(null);
      void queryClient.invalidateQueries({ queryKey: ["ai", "chat", workspaceId] });
    }
  };

  const submit = (event?: FormEvent) => {
    event?.preventDefault();
    const question = draft.trim();
    if (!question) return;
    if (user.preferences.ai_confirm) setConfirming(question);
    else void send(question);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  };

  const available = online && status.data?.available === true;
  const current = conversations.data?.find((c) => c.id === conversation);

  return (
    <aside
      aria-label={t("Assistant")}
      className="flex w-96 shrink-0 flex-col border-l border-border bg-bg-subtle print:hidden"
    >
      <div className="flex h-11 shrink-0 items-center gap-1 border-b border-border px-3">
        <Sparkles className="size-4 text-fg-muted" aria-hidden />
        <h2 className="text-[13px] font-medium">{t("Assistant")}</h2>
        <Menu>
          <MenuTrigger asChild>
            <Button
              variant="ghost"
              size="sm"
              className="ml-1 min-w-0 gap-1 px-1.5 text-fg-muted"
              disabled={!online}
            >
              <History className="size-3.5 shrink-0" />
              <span className="max-w-36 truncate text-[12px]">
                {current?.title ?? t("New conversation")}
              </span>
              <ChevronDown className="size-3 shrink-0" />
            </Button>
          </MenuTrigger>
          <MenuContent align="start" className="max-h-80 w-72 overflow-y-auto">
            <MenuItem icon={Plus} onSelect={() => void openConversation(null)}>
              {t("New conversation")}
            </MenuItem>
            {conversations.data?.length ? <MenuSeparator /> : null}
            {conversations.data?.map((c) => (
              <MenuItem key={c.id} onSelect={() => void openConversation(c.id)}>
                <span className="truncate">{c.title}</span>
              </MenuItem>
            ))}
            {conversation && (
              <>
                <MenuSeparator />
                <MenuItem icon={Trash2} onSelect={() => void removeConversation()}>
                  {t("Delete this conversation")}
                </MenuItem>
              </>
            )}
          </MenuContent>
        </Menu>
        <Button
          variant="ghost"
          size="icon"
          className="ml-auto"
          aria-label={t("Close the assistant")}
          title={t("Close the assistant")}
          onClick={onClose}
        >
          <X className="size-4" />
        </Button>
      </div>

      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-3 py-3">
        {!online ? (
          <p className="text-fg-muted">{t("The assistant needs the network.")}</p>
        ) : status.isLoading ? (
          <p className="text-fg-faint">{t("Loading…")}</p>
        ) : !available ? (
          <p className="text-fg-muted">{unavailableText(status.data?.reason ?? "no_key")}</p>
        ) : messages.length === 0 ? (
          <p className="text-fg-faint">
            {semantic
              ? t(
                  "Ask a question about this page or the whole workspace. Nothing is sent until you do.",
                )
              : t("Ask a question about this page and its subpages. Nothing is sent until you do.")}
          </p>
        ) : (
          messages.map((message) => (
            <Bubble
              key={message.id}
              message={message}
              onInsert={status.data?.available ? onInsert : undefined}
              onAnswer={
                streaming
                  ? undefined
                  : (confirm, approve) => answerTool(message.id, confirm, approve)
              }
            />
          ))
        )}
        <div ref={end} />
      </div>

      {available && (
        <form onSubmit={submit} className="flex flex-col gap-2 border-t border-border p-3">
          <ContextLine pages={pages} semantic={semantic} template={template} />
          <textarea
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKeyDown}
            rows={3}
            maxLength={20000}
            aria-label={t("Question for the assistant")}
            placeholder={t("Ask the assistant…")}
            className="w-full resize-none rounded-md border border-border bg-bg px-2.5 py-2 text-[13px] outline-none focus:border-accent"
          />
          <div className="flex items-center gap-2">
            <KeyPicker keys={keys} keyId={key?.id ?? null} model={model} onChange={choose} />
            {streaming ? (
              <Button
                type="button"
                size="sm"
                className="ml-auto gap-1.5"
                onClick={() => streaming.abort()}
              >
                <Square className="size-3.5" />
                {t("Stop")}
              </Button>
            ) : (
              <Button
                type="submit"
                size="sm"
                variant="primary"
                className="ml-auto gap-1.5"
                disabled={!draft.trim() || !model}
              >
                <Send className="size-3.5" />
                {t("Send")}
              </Button>
            )}
          </div>
        </form>
      )}

      <Dialog
        open={confirming !== null}
        onOpenChange={(open) => !open && setConfirming(null)}
        title={t("Send to the assistant?")}
        description={t("The question and these pages go to {{provider}} ({{model}}).", {
          provider: key?.label ?? "",
          model: model ?? "",
        })}
      >
        <div className="flex flex-col gap-4">
          <PageList pages={template ? [...pages, template] : pages} />
          {semantic && (
            <p className="text-[12px] text-fg-muted">
              {t("Passages of the workspace closest to the question are added.")}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setConfirming(null)}>
              {t("Cancel")}
            </Button>
            <Button
              variant="primary"
              onClick={() => {
                const question = confirming;
                setConfirming(null);
                if (question) void send(question);
              }}
            >
              {t("Send")}
            </Button>
          </div>
        </div>
      </Dialog>
    </aside>
  );
}

const TOOL_STATE: Record<ToolState, () => string> = {
  running: () => t("running…"),
  done: () => t("ran"),
  failed: () => t("failed to run"),
  refused: () => t("not run"),
};

function ToolLines({ message }: { message: ChatMessage }) {
  return (
    <>
      {message.unavailable && message.unavailable.length > 0 && (
        <p className="text-[12px] text-fg-faint">
          {t("Unreachable, without their tools: {{servers}}", {
            servers: message.unavailable.join(", "),
          })}
        </p>
      )}
      {message.tools && message.tools.length > 0 && (
        <ul className="flex flex-col gap-0.5 text-[12px] text-fg-faint">
          {message.tools.map((tool) => (
            <li key={tool.id} className="flex items-center gap-1.5">
              <Wrench className="size-3" />
              {t("{{server}} › {{tool}}: {{state}}", {
                server: tool.server,
                tool: tool.tool,
                state: TOOL_STATE[tool.state](),
              })}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

function ToolConfirmCard({
  confirm,
  onAnswer,
}: {
  confirm: ToolConfirm;
  onAnswer: (approve: boolean) => void;
}) {
  const args = Object.keys(confirm.arguments).length
    ? JSON.stringify(confirm.arguments, null, 2)
    : null;
  return (
    <div className="mt-1 flex flex-col gap-2 rounded-md border border-border p-2 text-[13px]">
      <p>
        {t("The assistant wants to use {{tool}} of {{server}}.", {
          tool: confirm.tool,
          server: confirm.server,
        })}
      </p>
      {confirm.description && <p className="text-[12px] text-fg-faint">{confirm.description}</p>}
      {args && (
        <pre className="max-h-40 overflow-auto rounded bg-bg-subtle p-2 text-[12px]">{args}</pre>
      )}
      <div className="flex gap-2">
        <Button size="sm" onClick={() => onAnswer(true)}>
          {t("Run")}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => onAnswer(false)}>
          {t("Don't run")}
        </Button>
      </div>
    </div>
  );
}

function Bubble({
  message,
  onInsert,
  onAnswer,
}: {
  message: ChatMessage;
  onInsert?: ((markdown: string) => Promise<string | null>) | undefined;
  onAnswer?: ((confirm: ToolConfirm, approve: boolean) => void) | undefined;
}) {
  const [inserting, setInserting] = useState(false);
  const [insertError, setInsertError] = useState<string | null>(null);
  if (message.role === "user") {
    return (
      <div className="flex flex-col items-end gap-1">
        <p className="max-w-[90%] rounded-lg bg-accent-subtle px-3 py-2 text-[13px] whitespace-pre-wrap">
          {message.content}
        </p>
        {message.pages && message.pages.length > 0 && (
          <p className="text-[11px] text-fg-faint">
            {t("Sent with {{count}} pages", { count: message.pages.length })}
          </p>
        )}
      </div>
    );
  }
  const confirm = message.confirm;
  return (
    <div className="flex flex-col gap-1">
      <ToolLines message={message} />
      {message.content ? (
        <Markdown source={message.content} />
      ) : message.pending ? (
        <p className="animate-pulse text-fg-faint">{t("Thinking…")}</p>
      ) : null}
      {confirm && onAnswer && (
        <ToolConfirmCard confirm={confirm} onAnswer={(approve) => onAnswer(confirm, approve)} />
      )}
      {message.error && (
        <p
          className={cn(
            "text-[12px]",
            message.error === "stopped" ? "text-fg-faint" : "text-danger",
          )}
        >
          {reasonText(message.error)}
        </p>
      )}
      {!message.pending && message.sources && message.sources.length > 0 && (
        <Sources pages={message.sources} />
      )}
      {onInsert && !message.pending && message.content.trim() && (
        <div className="mt-1 flex flex-col items-start gap-1">
          <Button
            size="sm"
            variant="ghost"
            className="gap-1.5"
            disabled={inserting}
            onClick={async () => {
              setInserting(true);
              setInsertError(await onInsert(message.content));
              setInserting(false);
            }}
          >
            <TextCursorInput className="size-3.5" />
            {t("Insert into the page")}
          </Button>
          {insertError && <p className="text-[12px] text-danger">{insertError}</p>}
        </div>
      )}
    </div>
  );
}

/** The pages whose passages were sent with a question, as links. */
function Sources({ pages }: { pages: { id: string; title: string }[] }) {
  return (
    <div className="mt-1 flex flex-col gap-1 text-[12px]">
      <span className="text-fg-faint">{t("Sources")}</span>
      <ul className="flex flex-wrap gap-1">
        {pages.map((page) => (
          <li key={page.id}>
            <a
              href={pagePath(page.id)}
              onClick={(event) => {
                if (event.metaKey || event.ctrlKey || event.shiftKey || event.button !== 0) return;
                event.preventDefault();
                navigateToPage(page.id);
              }}
              className="flex max-w-56 items-center gap-1 rounded-md border border-border bg-bg px-1.5 py-0.5 text-fg-muted hover:bg-bg-hover hover:text-fg"
            >
              <FileText className="size-3 shrink-0" aria-hidden />
              <span className="truncate">{page.title}</span>
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function PageList({ pages }: { pages: { id: string; title: string }[] }) {
  if (!pages.length) return <p className="text-fg-muted">{t("No page: only the question.")}</p>;
  return (
    <ul className="flex max-h-60 flex-col gap-1 overflow-y-auto">
      {pages.map((page) => (
        <li key={page.id} className="flex items-center gap-2 text-[13px]">
          <FileText className="size-3.5 shrink-0 text-fg-muted" aria-hidden />
          <span className="truncate">{page.title}</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * The discreet indicator of what a question sends: pages, passages found by meaning, the
 * template of the location (ADR 0033).
 */
export function ContextLine({
  pages,
  semantic = false,
  template = null,
}: {
  pages: { id: string; title: string }[];
  semantic?: boolean;
  template?: { id: string; title: string } | null;
}) {
  const [open, setOpen] = useState(false);
  const first = pages[0]?.title;
  const base = !first
    ? semantic
      ? t("Sends: the question and passages of the workspace")
      : t("Sends: the question only")
    : pages.length === 1
      ? t("Sends: “{{page}}”", { page: first })
      : t("Sends: “{{page}}” and {{count}} subpages", { page: first, count: pages.length - 1 });
  const extras = [
    first && semantic ? t("passages of the workspace") : null,
    template ? t("template “{{template}}”", { template: template.title }) : null,
  ].filter(Boolean);
  const label = extras.length ? `${base} + ${extras.join(" + ")}` : base;
  return (
    <div className="text-[12px] text-fg-faint">
      <button
        type="button"
        className="flex max-w-full items-center gap-1 truncate hover:text-fg-muted"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <FileText className="size-3 shrink-0" aria-hidden />
        <span className="truncate">{label}</span>
      </button>
      {open && (pages.length > 1 || template) && (
        <div className="mt-1 rounded-md border border-border bg-bg p-2">
          <PageList pages={template ? [...pages, template] : pages} />
        </div>
      )}
    </div>
  );
}

export function KeyPicker({
  keys,
  keyId,
  model,
  onChange,
}: {
  keys: ChatKey[];
  keyId: string | null;
  model: string | null;
  onChange: (choice: { key: string; model: string }) => void;
}) {
  const options = keys.flatMap((k) => k.models.map((m) => ({ key: k, model: m })));
  const current = options.find((o) => o.key.id === keyId && o.model.id === model);
  return (
    <select
      aria-label={t("Key and model")}
      title={
        current
          ? [levelLabel(current.key.level), current.key.label, quotaText(current.key)]
              .filter(Boolean)
              .join(" · ")
          : undefined
      }
      value={current ? `${current.key.id} ${current.model.id}` : ""}
      onChange={(event) => {
        const [key = "", ...rest] = event.target.value.split(" ");
        onChange({ key, model: rest.join(" ") });
      }}
      className="h-7 max-w-56 min-w-0 truncate rounded-md border border-border bg-bg px-1.5 text-[12px] text-fg-muted"
    >
      {keys.map((k) => {
        const left = quotaText(k);
        return (
          <optgroup
            key={k.id}
            label={`${k.label} · ${levelLabel(k.level)}${left ? ` · ${left}` : ""}`}
          >
            {k.models.map((m) => (
              <option
                key={m.id}
                value={`${k.id} ${m.id}`}
                disabled={k.exhausted && !(k.id === keyId && m.id === model)}
              >
                {m.label}
              </option>
            ))}
          </optgroup>
        );
      })}
    </select>
  );
}
