/**
 * Small editor where a comment is written (ADR 0031): paragraphs and people mentions ("@",
 * the members of the workspace, like in pages). Ctrl+Enter sends, Escape cancels.
 */
import { type Editor, mergeAttributes, Node, type Range } from "@tiptap/core";
import Document from "@tiptap/extension-document";
import Text from "@tiptap/extension-text";
import { Placeholder, UndoRedo } from "@tiptap/extensions";
import { PluginKey } from "@tiptap/pm/state";
import { EditorContent, type JSONContent, useEditor } from "@tiptap/react";
import Suggestion, { type SuggestionProps } from "@tiptap/suggestion";
import { UserRound } from "lucide-react";
import { forwardRef, useRef, useState } from "react";
import { t } from "./i18n.ts";
import { type PeopleHost, PeopleSupport, type PersonRef, peopleHostOf } from "./people.ts";
import type { MenuHandle } from "./suggestion-menu.tsx";
import { suggestionMenu, useSuggestionMenu } from "./suggestion-menu.tsx";

const Paragraph = Node.create({
  name: "paragraph",
  group: "block",
  content: "inline*",
  parseHTML: () => [{ tag: "p" }],
  renderHTML: ({ HTMLAttributes }) => [
    "p",
    mergeAttributes(HTMLAttributes, { class: "trameo-comment-p" }),
    0,
  ],
});

const commentMentionKey = new PluginKey("trameoCommentMention");

type MenuProps = SuggestionProps<PersonRef, PersonRef> & { empty: string };

const PeopleMenu = forwardRef<MenuHandle, MenuProps>(function PeopleMenu(
  { items, command, query, empty },
  ref,
) {
  const { active, setActive, list } = useSuggestionMenu(items, query, command, ref);
  if (items.length === 0) return <div className="trameo-slash trameo-slash-empty">{empty}</div>;
  return (
    <div ref={list} className="trameo-slash" role="listbox" aria-label={t("Mention a member")}>
      {items.map((person, index) => (
        <div
          key={person.id}
          role="option"
          tabIndex={-1}
          aria-selected={index === active}
          className="trameo-slash-item"
          onMouseEnter={() => setActive(index)}
          onMouseDown={(event) => {
            event.preventDefault();
            command(person);
          }}
        >
          <span className="trameo-slash-icon">
            <UserRound size={16} strokeWidth={1.75} />
          </span>
          <span className="trameo-slash-text">
            <span className="trameo-slash-title">{person.name}</span>
          </span>
        </div>
      ))}
    </div>
  );
});

function emptyMessage(editor: Editor, query: string): string {
  const host = peopleHostOf(editor);
  if (!host) return t("No member to mention");
  if (!host.ready()) return t("Loading members…");
  return t("No member matches “{{query}}”", { query });
}

/** A mention of a member, as in pages (`userId`, and the name at insertion). */
const CommentMention = Node.create({
  name: "mention",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  addAttributes: () => ({ userId: { default: null }, label: { default: null } }),
  parseHTML: () => [{ tag: 'span[data-type="mention"]' }],
  renderHTML: ({ node, HTMLAttributes }) => [
    "span",
    mergeAttributes({ "data-type": "mention", class: "trameo-mention" }, HTMLAttributes),
    `@${node.attrs.label ?? ""}`,
  ],
  renderText: ({ node }) => `@${node.attrs.label ?? ""}`,
  addProseMirrorPlugins() {
    return [
      Suggestion<PersonRef, PersonRef>({
        editor: this.editor,
        pluginKey: commentMentionKey,
        char: "@",
        allowSpaces: true,
        placement: "bottom-start",
        offset: { mainAxis: 6 },
        items: ({ query, editor }) => [...(peopleHostOf(editor)?.search(query, 8) ?? [])],
        command: ({ editor, range, props }: { editor: Editor; range: Range; props: PersonRef }) => {
          editor
            .chain()
            .focus()
            .insertContentAt(range, [
              { type: "mention", attrs: { userId: props.id, label: props.name } },
              { type: "text", text: " " },
            ])
            .run();
        },
        render: suggestionMenu(
          PeopleMenu,
          commentMentionKey,
          (props: SuggestionProps<PersonRef, PersonRef>): MenuProps => ({
            ...props,
            empty: emptyMessage(props.editor, props.query),
          }),
        ),
      }),
    ];
  },
});

export interface CommentComposerProps {
  people: PeopleHost | null;
  /** Body to edit (ProseMirror JSON); empty for a new comment. */
  initial?: JSONContent | null;
  /** Text typed earlier and not sent (#1221), shown in place of `initial`. */
  unsent?: JSONContent | null;
  /** Receives what is typed; null once it is sent, erased or cancelled. */
  onUnsent?(body: JSONContent | null): void;
  placeholder: string;
  submitLabel: string;
  autofocus?: boolean;
  /** Receives the body; the composer is emptied after. */
  onSubmit(body: JSONContent): void;
  /** Shows a "Cancel" button, also run by Escape. */
  onCancel?: () => void;
}

/** Whether a body holds a text or a mention. */
function hasText(node: JSONContent | null): boolean {
  if (!node) return false;
  if (node.type === "mention" || node.text?.trim()) return true;
  return (node.content ?? []).some(hasText);
}

function isEmpty(editor: Editor): boolean {
  let found = false;
  editor.state.doc.descendants((node) => {
    if (node.type.name === "mention" || (node.isText && node.text?.trim())) found = true;
    return !found;
  });
  return !found;
}

/** Strips the trailing empty paragraphs. */
function cleaned(json: JSONContent): JSONContent {
  const content = [...(json.content ?? [])];
  while (content.length > 1 && !content[content.length - 1]?.content?.length) content.pop();
  return { ...json, content };
}

export function CommentComposer({
  people,
  initial = null,
  placeholder,
  submitLabel,
  autofocus = false,
  unsent = null,
  onUnsent,
  onSubmit,
  onCancel,
}: CommentComposerProps) {
  const submit = useRef<() => void>(() => {});
  const cancel = useRef(onCancel);
  cancel.current = onCancel
    ? () => {
        onUnsent?.(null);
        onCancel();
      }
    : undefined;
  const [empty, setEmpty] = useState(!hasText(unsent ?? initial));
  const editor = useEditor(
    {
      extensions: [
        Document,
        Paragraph,
        Text,
        CommentMention,
        UndoRedo,
        PeopleSupport.configure({ host: people }),
        Placeholder.configure({ placeholder }),
      ],
      content: unsent ?? initial,
      autofocus: autofocus ? "end" : false,
      editorProps: {
        attributes: { class: "trameo-comment-input", "aria-label": placeholder },
        handleKeyDown: (_view, event) => {
          if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
            event.preventDefault();
            submit.current();
            return true;
          }
          if (event.key === "Escape" && cancel.current) {
            event.preventDefault();
            cancel.current();
            return true;
          }
          return false;
        },
      },
      onUpdate: ({ editor: e }) => {
        const nothing = isEmpty(e);
        setEmpty(nothing);
        onUnsent?.(nothing ? null : e.getJSON());
      },
    },
    [people, placeholder],
  );
  submit.current = () => {
    if (!editor || isEmpty(editor)) return;
    onSubmit(cleaned(editor.getJSON()));
    editor.commands.clearContent(true);
    onUnsent?.(null);
  };
  return (
    <div className="trameo-comment-composer">
      <EditorContent editor={editor} />
      <div className="trameo-comment-composer-actions">
        {onCancel && (
          <button
            type="button"
            className="trameo-comment-button"
            onClick={() => cancel.current?.()}
          >
            {t("Cancel")}
          </button>
        )}
        <button
          type="button"
          className="trameo-comment-button trameo-comment-button-primary"
          disabled={empty}
          title={`${submitLabel} (Ctrl+Enter)`}
          onClick={() => submit.current()}
        >
          {submitLabel}
        </button>
      </div>
    </div>
  );
}
