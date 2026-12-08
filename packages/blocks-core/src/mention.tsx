/**
 * People mentions: "@" looks for a member of the workspace. The mention keeps the member's
 * id and their name at insertion time; it shows the current name.
 *
 * An imported mention (Notion…) whose person has no Trameo account is kept "flat": an
 * empty `userId`, the original name and the source (`origin`). It is highlighted, with a
 * tooltip that explains why it is linked to nobody.
 */
import { type Editor, mergeAttributes, Node, type Range } from "@tiptap/core";
import { PluginKey } from "@tiptap/pm/state";
import {
  type NodeViewProps,
  NodeViewWrapper,
  ReactNodeViewRenderer,
  ReactRenderer,
} from "@tiptap/react";
import Suggestion, {
  exitSuggestion,
  type SuggestionKeyDownProps,
  type SuggestionProps,
} from "@tiptap/suggestion";
import {
  type BlockDefinition,
  DEFAULT_DATE_SETTINGS,
  dateHostOf,
  type MarkdownContext,
  type PersonRef,
  peopleHostOf,
  usePerson,
} from "@trameo/editor";
import { AtSign, CalendarDays, UserRound } from "lucide-react";
import { Fragment, forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import { type DateSuggestion, dateSuggestions } from "./date.tsx";
import { msg, t } from "./i18n.ts";

function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/** Tooltip of a mention, depending on whether it is linked to a member or not. */
export function mentionTitle(
  label: string,
  origin: string | null,
  status: "member" | "absent" | "unknown" | "unlinked",
): string | undefined {
  if (status === "unlinked") {
    return origin
      ? t("Mention imported from {{origin}}: “{{label}}” is not linked to any Trameo member.", {
          origin,
          label,
        })
      : t("“{{label}}” is not linked to any Trameo member.", { label });
  }
  if (status === "absent") return t("“{{label}}” is no longer part of this workspace.", { label });
  return undefined;
}

function MentionView({ node, editor, selected }: NodeViewProps) {
  const userId = textOf(node.attrs.userId);
  const stored = textOf(node.attrs.label) ?? t("Person");
  const origin = textOf(node.attrs.origin);
  const state = usePerson(editor, userId);
  const status = userId === null ? "unlinked" : state.status;
  const name = state.status === "member" ? state.person.name : stored;
  return (
    <NodeViewWrapper
      as="span"
      className="trameo-mention"
      // NodeViewWrapper forces `white-space: normal`: the name must not wrap.
      style={{ whiteSpace: "nowrap" }}
      data-status={status}
      data-selected={selected || undefined}
      title={mentionTitle(name, origin, status)}
    >
      @{name}
      {status === "unlinked" && origin && (
        <span className="trameo-mention-origin" aria-hidden>
          {origin}
        </span>
      )}
    </NodeViewWrapper>
  );
}

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    mention: {
      /** Replaces `range` with a mention of the person. */
      insertMention: (range: Range, person: PersonRef) => ReturnType;
    };
  }
}

interface MenuHandle {
  onKeyDown(event: KeyboardEvent): boolean;
}

type Item =
  | { kind: "person"; person: PersonRef }
  | { kind: "date"; date: DateSuggestion }
  | { kind: "empty"; message: string };
type MenuProps = SuggestionProps<Item, Item>;

const PeopleMenu = forwardRef<MenuHandle, MenuProps>(function PeopleMenu(
  { items, command, query },
  ref,
) {
  const [active, setActive] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const choices = items.filter((item) => item.kind !== "empty");

  // biome-ignore lint/correctness/useExhaustiveDependencies: back to the top on every search.
  useEffect(() => setActive(0), [query]);
  useEffect(() => {
    list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  useImperativeHandle(ref, () => ({
    onKeyDown(event) {
      if (choices.length === 0) return false;
      if (event.key === "ArrowDown") {
        setActive((i) => (i + 1) % choices.length);
        return true;
      }
      if (event.key === "ArrowUp") {
        setActive((i) => (i - 1 + choices.length) % choices.length);
        return true;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        const item = choices[active];
        if (item) command(item);
        return true;
      }
      return false;
    },
  }));

  if (choices.length === 0) {
    const empty = items.find((item) => item.kind === "empty");
    return (
      <div className="trameo-slash trameo-slash-empty">
        {empty?.kind === "empty" ? empty.message : t("Person")}
      </div>
    );
  }
  const option = (item: Item, index: number) => {
    if (item.kind === "empty") return null;
    const isDate = item.kind === "date";
    return (
      <div
        key={isDate ? `date:${item.date.title}` : item.person.id}
        role="option"
        tabIndex={-1}
        data-index={index}
        aria-selected={index === active}
        className="trameo-slash-item"
        onMouseEnter={() => setActive(index)}
        onMouseDown={(event) => {
          event.preventDefault();
          command(item);
        }}
      >
        <span className="trameo-slash-icon">
          {isDate ? (
            <CalendarDays size={16} strokeWidth={1.75} />
          ) : (
            <UserRound size={16} strokeWidth={1.75} />
          )}
        </span>
        <span className="trameo-slash-text">
          <span className="trameo-slash-title">{isDate ? item.date.title : item.person.name}</span>
          {isDate && item.date.hint !== item.date.title && (
            <span className="trameo-slash-description">{item.date.hint}</span>
          )}
        </span>
      </div>
    );
  };
  const groups: Array<[string, Item["kind"]]> = [
    [t("Workspace members"), "person"],
    [t("Dates"), "date"],
  ];
  // The order of the groups follows the choices' (the typed date first, otherwise the members).
  if (choices[0]?.kind === "date") groups.reverse();
  return (
    <div
      ref={list}
      className="trameo-slash"
      role="listbox"
      aria-label={t("Mention a person or a date")}
    >
      {groups.map(([title, kind]) =>
        choices.some((item) => item.kind === kind) ? (
          <Fragment key={kind}>
            <div className="trameo-slash-group">{title}</div>
            {choices.map((item, index) => (item.kind === kind ? option(item, index) : null))}
          </Fragment>
        ) : null,
      )}
    </div>
  );
});

export const mentionKey = new PluginKey("trameoMention");

function suggestions(editor: Editor, query: string): Item[] {
  const settings = dateHostOf(editor)?.settings() ?? DEFAULT_DATE_SETTINGS;
  const dates: Item[] = dateSuggestions(query, settings).map((date) => ({ kind: "date", date }));
  const host = peopleHostOf(editor);
  const people: Item[] = host?.ready()
    ? host.search(query, 10).map((person) => ({ kind: "person", person }))
    : [];
  // A typed date ("3/9") comes before the members; otherwise the members first.
  const typed = dates[0]?.kind === "date" && dates[0].date.hint === "Date";
  const items = typed ? [...dates, ...people] : [...people, ...dates];
  if (items.length > 0) return items;
  const message = !host
    ? t("No date matches “{{query}}”", { query })
    : !host.ready()
      ? t("Loading members…")
      : t("No member or date matches “{{query}}”", { query });
  return [{ kind: "empty", message }];
}

export const Mention = Node.create({
  name: "mention",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  addAttributes() {
    const text = (name: string, attr: string) => ({
      default: null,
      parseHTML: (element: HTMLElement) => textOf(element.getAttribute(`data-${attr}`)),
      renderHTML: (attributes: Record<string, unknown>) =>
        textOf(attributes[name]) ? { [`data-${attr}`]: attributes[name] } : {},
    });
    return {
      userId: text("userId", "user-id"),
      label: text("label", "label"),
      origin: text("origin", "origin"),
    };
  },
  parseHTML: () => [{ tag: 'span[data-type="mention"]' }],
  renderHTML: ({ node, HTMLAttributes }) => [
    "span",
    mergeAttributes({ "data-type": "mention", class: "trameo-mention" }, HTMLAttributes),
    `@${textOf(node.attrs.label) ?? t("Person")}`,
  ],
  renderText: ({ node }) => `@${textOf(node.attrs.label) ?? t("Person")}`,
  addNodeView: () => ReactNodeViewRenderer(MentionView, { as: "span" }),
  addCommands() {
    return {
      insertMention:
        (range, person) =>
        ({ chain }) =>
          chain()
            .insertContentAt(range, [
              { type: this.name, attrs: { userId: person.id, label: person.name } },
              { type: "text", text: " " },
            ])
            .run(),
    };
  },
  addProseMirrorPlugins() {
    return [
      Suggestion<Item, Item>({
        editor: this.editor,
        pluginKey: mentionKey,
        char: "@",
        allowSpaces: true,
        placement: "bottom-start",
        offset: { mainAxis: 6 },
        allow: ({ state, range }) => {
          const parent = state.doc.resolve(range.from).parent;
          return parent.type.spec.code !== true;
        },
        items: ({ query, editor }) => suggestions(editor, query),
        command: ({ editor, range, props }) => {
          if (props.kind === "person")
            editor.chain().focus().insertMention(range, props.person).run();
          else if (props.kind === "date")
            editor.chain().focus().insertDate(props.date.start, { range }).run();
        },
        render: () => {
          let renderer: ReactRenderer<MenuHandle, MenuProps> | null = null;
          let unmount: (() => void) | null = null;
          return {
            onStart: (props) => {
              renderer = new ReactRenderer(PeopleMenu, {
                props,
                editor: props.editor,
                className: "trameo-suggestion",
              });
              unmount = props.mount(renderer.element as HTMLElement);
            },
            onUpdate: (props) => renderer?.updateProps(props),
            onKeyDown: ({ event, view }: SuggestionKeyDownProps) => {
              if (event.key === "Escape") {
                exitSuggestion(view, mentionKey);
                return true;
              }
              return renderer?.ref?.onKeyDown(event) ?? false;
            },
            onExit: () => {
              unmount?.();
              renderer?.destroy();
              renderer = null;
              unmount = null;
            },
          };
        },
      }),
    ];
  },
});

function label(attrs: Readonly<Record<string, unknown>> | undefined): string {
  return textOf(attrs?.label) ?? t("Person");
}

export const mention: BlockDefinition = {
  type: "mention",
  version: 1,
  extensions: [Mention],
  toMarkdown: (node, ctx: MarkdownContext) => `@${ctx.escape(label(node.attrs))}`,
  plainText: (node) => `@${label(node.attrs)}`,
  slash: [
    {
      id: "mention",
      command: "mention",
      title: msg("Mention a person"),
      description: msg("Or type “@” in the text"),
      keywords: [msg("mention"), msg("person"), msg("member"), msg("user"), "@"],
      icon: AtSign,
      group: msg("Other blocks"),
      isAvailable: (editor) => peopleHostOf(editor) !== null,
      run: (editor, range) => editor.chain().focus().deleteRange(range).insertContent("@").run(),
    },
  ],
};
