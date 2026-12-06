/**
 * Editing text with the assistant (ADR 0032, #79): a passage (formatting bar) or the page
 * ("/assistant", page menu). The editor strikes the passage through and shows the proposal
 * right after it (`showProposal`); nothing is written until the person accepts. If someone
 * changes the passage meanwhile, the proposal is outdated: it can be asked again on the
 * current text, or dropped.
 *
 * Images (#80) follow the same path: "/ai-image" asks for a description, the image is
 * proposed where the caret was, and goes into the page only if accepted.
 */
import { useQuery } from "@tanstack/react-query";
import type { Schemas } from "@trameo/api-client";
import {
  acceptProposal,
  type BlockNode,
  clearProposal,
  type EditHost,
  type Editor,
  type EditScope,
  type EditTarget,
  editTarget,
  imageTarget,
  type ProposalStatus,
  proposalTarget,
  showProposal,
} from "@trameo/editor";
import { Button, Dialog } from "@trameo/ui";
import { FileText, ImagePlus, Sparkles } from "lucide-react";
import {
  type FormEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { createPortal } from "react-dom";
import { registry } from "../modules.ts";
import { KeyPicker, readChoice, saveChoice, unavailableText } from "./ai.tsx";
import { ProposalView, useWriter } from "./ai-write.tsx";
import { api } from "./api.ts";
import { t } from "./i18n.ts";
import { useUser } from "./session.tsx";
import { useConnectionStatus } from "./sync.ts";

type Action = NonNullable<Schemas["EditIn"]["action"]>;

const ACTIONS: { id: Action; label: () => string }[] = [
  { id: "improve", label: () => t("Improve the writing") },
  { id: "fix", label: () => t("Fix spelling and grammar") },
  { id: "shorter", label: () => t("Make shorter") },
  { id: "longer", label: () => t("Make longer") },
  { id: "formal", label: () => t("More formal") },
  { id: "casual", label: () => t("More casual") },
  { id: "translate_en", label: () => t("Translate into English") },
  { id: "translate_fr", label: () => t("Translate into French") },
  { id: "list", label: () => t("Turn into a list") },
  { id: "table", label: () => t("Turn into a table") },
  { id: "headings", label: () => t("Structure with headings") },
];

interface Choice {
  scope: EditScope;
  action: Action | null;
  instruction: string | null;
  key_id: string;
  model: string;
}

function useEditStatus(
  path: "/api/v1/ai/edit" | "/api/v1/ai/image",
  workspaceId: string | null,
  enabled: boolean,
) {
  return useQuery({
    queryKey: ["ai", path, workspaceId],
    enabled: enabled && workspaceId !== null,
    queryFn: async () =>
      (
        await api.GET(path, {
          params: { query: { workspace_id: workspaceId ?? "" } },
        })
      ).data ?? null,
    staleTime: 30_000,
    retry: false,
  });
}

type Shape = NonNullable<Schemas["ImageIn"]["shape"]>;

interface ImageChoice {
  prompt: string;
  shape: Shape;
  key_id: string;
  model: string;
}

/**
 * The assistant's edits of a page: the host given to the editor, the dialog, and the
 * proposal (drawn inside the editor, or below it once its passage is gone).
 */
export function useAssistantEdits({
  workspaceId,
  pageId,
  editor,
  editable,
  pageTitle,
}: {
  workspaceId: string | null;
  pageId: string;
  editor: Editor | null;
  editable: boolean;
  pageTitle: (id: string) => string | null;
}): { host: EditHost; dialog: ReactNode; proposal: ReactNode } {
  const connection = useConnectionStatus();
  const online = connection === "online" || connection === "connecting";
  const status = useEditStatus("/api/v1/ai/edit", workspaceId, editable && online);
  const imageStatus = useEditStatus("/api/v1/ai/image", workspaceId, editable && online);
  const [imaging, setImaging] = useState(false);
  const writer = useWriter();
  const [asking, setAsking] = useState<{
    scope: EditScope;
    target: EditTarget | "unsupported" | "empty";
  } | null>(null);
  const [element, setElement] = useState<HTMLElement | null>(null);
  const [place, setPlace] = useState<ProposalStatus | null>(null);
  const last = useRef<Choice | null>(null);
  const editorRef = useRef(editor);
  editorRef.current = editor;
  const allowed = useRef(false);
  allowed.current = editable && online && status.data?.available === true;
  const allowedImage = useRef(false);
  allowedImage.current = editable && online && imageStatus.data?.available === true;
  const titleRef = useRef(pageTitle);
  titleRef.current = pageTitle;

  // Stable: the editor is rebuilt when its hosts change.
  const host = useMemo<EditHost>(
    () => ({
      canEdit: () => allowed.current,
      edit: (scope) => {
        const current = editorRef.current;
        if (current) setAsking({ scope, target: editTarget(current.state, scope) });
      },
      canGenerateImage: () => allowedImage.current,
      generateImage: () => setImaging(true),
    }),
    [],
  );

  const forget = useCallback(() => {
    writer.clear();
    const current = editorRef.current;
    if (current) clearProposal(current);
    setElement(null);
    setPlace(null);
  }, [writer.clear]);

  // A new editor (another language, for example) no longer shows the proposal.
  // biome-ignore lint/correctness/useExhaustiveDependencies: on a change of editor only.
  useEffect(() => () => forget(), [editor]);

  const begin = (target: EditTarget, choice: Choice) => {
    const current = editorRef.current;
    if (!current || !workspaceId) return;
    const box = document.createElement("div");
    box.className = "trameo-ai-proposal";
    box.contentEditable = "false";
    if (!showProposal(current, target, box, setPlace)) return;
    // The selection would hide the struck-through text: the caret goes after it.
    current.commands.setTextSelection(current.state.selection.to);
    // Without the focus (the dialog had it), the browser keeps painting the old selection.
    if (!current.view.hasFocus()) window.getSelection()?.removeAllRanges();
    setElement(box);
    last.current = choice;
    const markdown = registry
      .toMarkdown({ type: "doc", content: target.blocks } as BlockNode, {
        pageTitle: (id) => titleRef.current(id),
      })
      .trim();
    void writer.start({
      path: "/api/v1/ai/edit",
      body: {
        workspace_id: workspaceId,
        page_id: pageId,
        scope: choice.scope,
        markdown,
        action: choice.action,
        instruction: choice.instruction,
        key_id: choice.key_id,
        model: choice.model,
      },
    });
  };

  const beginImage = (choice: ImageChoice) => {
    const current = editorRef.current;
    if (!current || !workspaceId) return;
    const target = imageTarget(current);
    if (!target) return;
    const box = document.createElement("div");
    box.className = "trameo-ai-proposal";
    box.contentEditable = "false";
    if (!showProposal(current, target, box, setPlace)) return;
    setElement(box);
    last.current = null;
    void writer.start({
      path: "/api/v1/ai/image",
      body: {
        workspace_id: workspaceId,
        page_id: pageId,
        prompt: choice.prompt,
        shape: choice.shape,
        key_id: choice.key_id,
        model: choice.model,
      },
    });
  };

  const accept = () => {
    const current = editorRef.current;
    const blocks = writer.proposal?.blocks;
    if (!current || !blocks) return;
    const result = acceptProposal(current, blocks);
    if (result === "accepted") {
      writer.clear();
      setElement(null);
      setPlace(null);
    } else if (result === "invalid") {
      writer.fail("insert_failed");
    }
  };

  const retry = () => {
    const current = editorRef.current;
    const target = current ? proposalTarget(current) : null;
    if (target && last.current) begin(target, last.current);
  };

  const view = writer.proposal ? (
    <ProposalView
      proposal={writer.proposal}
      outdated={place?.outdated ?? false}
      lost={place !== null && place.range === null}
      onAccept={accept}
      onReject={forget}
      onStop={writer.stop}
      onRetry={place?.range && !writer.proposal.image ? retry : undefined}
    />
  ) : null;
  const proposal =
    view && element && place?.range ? createPortal(view, element) : view && place ? view : null;

  const dialog = (
    <EditDialog
      open={asking !== null}
      onOpenChange={(open) => !open && setAsking(null)}
      scope={asking?.scope ?? "selection"}
      target={asking?.target ?? "empty"}
      keys={status.data?.keys ?? []}
      reason={online ? (status.data?.reason ?? null) : "offline"}
      onStart={(choice) => {
        const target = asking?.target;
        setAsking(null);
        if (target && typeof target === "object") begin(target, choice);
      }}
    />
  );
  const imageDialog = (
    <ImageDialog
      open={imaging}
      onOpenChange={setImaging}
      keys={imageStatus.data?.keys ?? []}
      reason={online ? (imageStatus.data?.reason ?? null) : "offline"}
      onStart={(choice) => {
        setImaging(false);
        beginImage(choice);
      }}
    />
  );
  return {
    host,
    dialog: (
      <>
        {dialog}
        {imageDialog}
      </>
    ),
    proposal,
  };
}

const SHAPES: { id: Shape; label: () => string }[] = [
  { id: "square", label: () => t("Square") },
  { id: "landscape", label: () => t("Landscape") },
  { id: "portrait", label: () => t("Portrait") },
];

function ImageDialog({
  open,
  onOpenChange,
  keys,
  reason,
  onStart,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  keys: Schemas["ChatKeyOut"][];
  reason: Schemas["WriteStatusOut"]["reason"] | "offline";
  onStart: (choice: ImageChoice) => void;
}) {
  const user = useUser();
  const [prompt, setPrompt] = useState("");
  const [shape, setShape] = useState<Shape>("square");
  const [choice, setChoice] = useState(() => readChoice("image"));
  const key = keys.find((k) => k.id === choice?.key) ?? keys[0];
  const model =
    key && choice?.key === key.id && key.models.some((m) => m.id === choice.model)
      ? choice.model
      : (key?.model ?? null);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const text = prompt.trim();
    if (!text || !key || !model) return;
    onStart({ prompt: text, shape, key_id: key.id, model });
    setPrompt("");
  };

  let body: ReactNode;
  if (reason === "offline")
    body = <p className="text-fg-muted">{t("The assistant needs the network.")}</p>;
  else if (reason === "no_key")
    body = (
      <p className="text-fg-muted">
        {t(
          "No key you may use here gives access to a model that generates images. Add a key of a provider that offers one, such as OpenAI or Google.",
        )}
      </p>
    );
  else if (reason) body = <p className="text-fg-muted">{unavailableText(reason)}</p>;
  else {
    body = (
      <form onSubmit={submit} className="flex flex-col gap-3">
        <textarea
          value={prompt}
          onChange={(event) => setPrompt(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
              event.currentTarget.form?.requestSubmit();
            }
          }}
          rows={3}
          maxLength={4000}
          // biome-ignore lint/a11y/noAutofocus: the dialog opens to type the description.
          autoFocus
          aria-label={t("Description of the image")}
          placeholder={t("A yellow tram climbing a street of Lisbon, in watercolour…")}
          className="w-full resize-y rounded-md border border-border bg-bg px-2.5 py-2 text-[13px] outline-none focus:border-accent"
        />
        <fieldset className="flex items-center gap-1.5">
          <legend className="sr-only">{t("Shape")}</legend>
          {SHAPES.map((option) => (
            <Button
              key={option.id}
              type="button"
              size="sm"
              variant={shape === option.id ? "primary" : "secondary"}
              aria-pressed={shape === option.id}
              onClick={() => setShape(option.id)}
            >
              {option.label()}
            </Button>
          ))}
        </fieldset>
        {user.preferences.ai_confirm && (
          <p className="text-[12px] text-fg-muted">
            {t("The description goes to {{provider}} ({{model}}).", {
              provider: key?.label ?? "",
              model: model ?? "",
            })}
          </p>
        )}
        <div className="flex items-center gap-2">
          <KeyPicker
            keys={keys}
            keyId={key?.id ?? null}
            model={model}
            onChange={(next) => {
              setChoice(next);
              saveChoice(next, "image");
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
            <ImagePlus className="size-3.5" />
            {t("Generate")}
          </Button>
        </div>
      </form>
    );
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("Generate an image with the assistant")}
      description={t(
        "The image appears in the page where the caret is. Nothing changes until you accept it.",
      )}
    >
      {body}
    </Dialog>
  );
}

function EditDialog({
  open,
  onOpenChange,
  scope,
  target,
  keys,
  reason,
  onStart,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  scope: EditScope;
  target: EditTarget | "unsupported" | "empty";
  keys: Schemas["ChatKeyOut"][];
  reason: Schemas["WriteStatusOut"]["reason"] | "offline";
  onStart: (choice: Choice) => void;
}) {
  const user = useUser();
  const [instruction, setInstruction] = useState("");
  const [choice, setChoice] = useState(readChoice);
  const key = keys.find((k) => k.id === choice?.key) ?? keys[0];
  const model =
    key && choice?.key === key.id && key.models.some((m) => m.id === choice.model)
      ? choice.model
      : (key?.model ?? null);

  const start = (action: Action | null, text: string | null) => {
    if (!key || !model) return;
    onStart({ scope, action, instruction: text, key_id: key.id, model });
    setInstruction("");
  };
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (instruction.trim()) start(null, instruction.trim());
  };

  let body: ReactNode;
  if (reason === "offline")
    body = <p className="text-fg-muted">{t("The assistant needs the network.")}</p>;
  else if (reason) body = <p className="text-fg-muted">{unavailableText(reason)}</p>;
  else if (target === "unsupported") {
    body = (
      <p className="text-fg-muted">
        {t(
          "This text holds blocks the assistant cannot edit (files, databases, synced blocks, mentions…). Select only text, lists or tables.",
        )}
      </p>
    );
  } else if (target === "empty") {
    body = <p className="text-fg-muted">{t("There is no text to edit here.")}</p>;
  } else {
    body = (
      <form onSubmit={submit} className="flex flex-col gap-3">
        <p className="flex items-center gap-1 text-[12px] text-fg-faint">
          <FileText className="size-3 shrink-0" aria-hidden />
          {scope === "page" ? t("Sends: the text of the page") : t("Sends: the selected text")}
        </p>
        {user.preferences.ai_confirm && (
          <p className="text-[12px] text-fg-muted">
            {t("The text goes to {{provider}} ({{model}}).", {
              provider: key?.label ?? "",
              model: model ?? "",
            })}
          </p>
        )}
        <div className="flex flex-wrap gap-1.5">
          {ACTIONS.map((action) => (
            <Button
              key={action.id}
              type="button"
              size="sm"
              disabled={!model}
              onClick={() => start(action.id, null)}
            >
              {action.label()}
            </Button>
          ))}
        </div>
        <textarea
          value={instruction}
          onChange={(event) => setInstruction(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
              event.currentTarget.form?.requestSubmit();
            }
          }}
          rows={2}
          maxLength={20000}
          aria-label={t("Another change")}
          placeholder={t("Or describe the change: “in Italian”, “as a checklist”…")}
          className="w-full resize-y rounded-md border border-border bg-bg px-2.5 py-2 text-[13px] outline-none focus:border-accent"
        />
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
            disabled={!instruction.trim() || !model}
          >
            <Sparkles className="size-3.5" />
            {t("Edit")}
          </Button>
        </div>
      </form>
    );
  }
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title={
        scope === "page"
          ? t("Edit the page with the assistant")
          : t("Edit the selection with the assistant")
      }
      description={t(
        "The proposal appears in the page, beside the text it replaces. Nothing changes until you accept it.",
      )}
    >
      {body}
    </Dialog>
  );
}
