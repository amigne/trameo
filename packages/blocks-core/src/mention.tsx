/**
 * Mentions de personnes : « @ » cherche un membre de l'espace. La mention garde l'identifiant
 * du membre et son nom au moment de l'insertion ; elle affiche le nom actuel.
 *
 * Une mention importée (Notion…) dont la personne n'a pas de compte Trameo est gardée « à
 * plat » : `userId` vide, le nom d'origine et la source (`origin`). Elle est mise en
 * évidence, avec une infobulle qui explique pourquoi elle n'est reliée à personne.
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

function textOf(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/** Infobulle d'une mention, selon qu'elle est reliée à un membre ou non. */
export function mentionTitle(
  label: string,
  origin: string | null,
  status: "member" | "absent" | "unknown" | "unlinked",
): string | undefined {
  if (status === "unlinked") {
    return origin
      ? `Mention importée de ${origin} : « ${label} » n'est reliée à aucun membre de Trameo.`
      : `« ${label} » n'est relié à aucun membre de Trameo.`;
  }
  if (status === "absent") return `« ${label} » ne fait plus partie de cet espace.`;
  return undefined;
}

function MentionView({ node, editor, selected }: NodeViewProps) {
  const userId = textOf(node.attrs.userId);
  const stored = textOf(node.attrs.label) ?? "Personne";
  const origin = textOf(node.attrs.origin);
  const state = usePerson(editor, userId);
  const status = userId === null ? "unlinked" : state.status;
  const name = state.status === "member" ? state.person.name : stored;
  return (
    <NodeViewWrapper
      as="span"
      className="trameo-mention"
      // NodeViewWrapper impose `white-space: normal` : le nom ne doit pas être coupé.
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
      /** Remplace `range` par une mention de la personne. */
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

  // biome-ignore lint/correctness/useExhaustiveDependencies: on revient en tête à chaque recherche.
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
        {empty?.kind === "empty" ? empty.message : "Personne"}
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
    ["Membres de l'espace", "person"],
    ["Dates", "date"],
  ];
  // L'ordre des groupes suit celui des choix (la date tapée en tête, sinon les membres).
  if (choices[0]?.kind === "date") groups.reverse();
  return (
    <div
      ref={list}
      className="trameo-slash"
      role="listbox"
      aria-label="Mentionner une personne ou une date"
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
  // Une date tapée (« 3/9 ») passe avant les membres ; sinon les membres d'abord.
  const typed = dates[0]?.kind === "date" && dates[0].date.hint === "Date";
  const items = typed ? [...dates, ...people] : [...people, ...dates];
  if (items.length > 0) return items;
  const message = !host
    ? `Aucune date ne correspond à « ${query} »`
    : !host.ready()
      ? "Chargement des membres…"
      : `Aucun membre ni date ne correspond à « ${query} »`;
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
    `@${textOf(node.attrs.label) ?? "Personne"}`,
  ],
  renderText: ({ node }) => `@${textOf(node.attrs.label) ?? "Personne"}`,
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
              renderer = new ReactRenderer(PeopleMenu, { props, editor: props.editor });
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
  return textOf(attrs?.label) ?? "Personne";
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
      title: "Mentionner une personne",
      description: "Ou tapez « @ » dans le texte",
      keywords: ["mention", "personne", "membre", "@", "people", "utilisateur"],
      icon: AtSign,
      group: "Autres blocs",
      isAvailable: (editor) => peopleHostOf(editor) !== null,
      run: (editor, range) => editor.chain().focus().deleteRange(range).insertContent("@").run(),
    },
  ],
};
