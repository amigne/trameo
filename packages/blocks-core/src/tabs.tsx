/**
 * Onglets (issue #7) : plusieurs volets dont un seul est visible à la fois. Chaque volet
 * (`tab`) a un titre, une icône facultative et des blocs.
 *
 * L'onglet ouvert n'est pas enregistré : chacun voit la page à sa façon, et le premier
 * onglet s'ouvre par défaut. Quand le curseur entre dans un volet caché (au clavier,
 * par exemple), ce volet s'ouvre. À l'impression, tous les volets sont affichés avec leur titre.
 * En Markdown, chaque volet devient un `<details>` (le premier ouvert).
 */
import { type Editor, mergeAttributes, Node } from "@tiptap/core";
import type { Node as PMNode } from "@tiptap/pm/model";
import { TextSelection } from "@tiptap/pm/state";
import type { NodeView } from "@tiptap/pm/view";
import {
  NodeViewContent,
  type NodeViewProps,
  NodeViewWrapper,
  ReactNodeViewRenderer,
} from "@tiptap/react";
import {
  type BlockDefinition,
  type BlockNode,
  IconGlyph,
  type MarkdownContext,
  type ToolbarItem,
  useEditable,
} from "@trameo/editor";
import { ArrowLeftToLine, ArrowRightToLine, FolderPlus, Plus, Rows3, Trash2 } from "lucide-react";
import { type KeyboardEvent, useEffect, useId, useLayoutEffect, useRef, useState } from "react";

export const MAX_TABS = 20;

function textOf(value: unknown): string | null {
  return typeof value === "string" && value.trim() !== "" ? value : null;
}

/** Titre affiché d'un volet : le sien, ou « Onglet n ». */
export function tabTitle(attrs: Readonly<Record<string, unknown>> | undefined, index: number) {
  return textOf(attrs?.title)?.trim() ?? `Onglet ${index + 1}`;
}

declare module "@tiptap/core" {
  interface Commands<ReturnType> {
    tabs: {
      /** Insère des onglets (deux volets vides) à la place du bloc courant s'il est vide. */
      insertTabs: () => ReturnType;
      /** Ajoute un volet après celui du curseur (ou à la fin) et y place le curseur. */
      addTab: (options?: { tabsPos?: number }) => ReturnType;
      /** Déplace le volet du curseur d'un cran. */
      moveTab: (direction: -1 | 1) => ReturnType;
      /** Supprime le volet du curseur ; le dernier volet sort des onglets. */
      deleteTab: () => ReturnType;
      /** Retire les onglets : chaque volet devient un titre suivi de son contenu. */
      unwrapTabs: () => ReturnType;
    };
  }
}

/** Volet et onglets qui contiennent le curseur. */
function around(state: Editor["state"]) {
  const { $from } = state.selection;
  for (let depth = $from.depth; depth > 1; depth--) {
    if ($from.node(depth).type.name === "tab" && $from.node(depth - 1).type.name === "tabs") {
      return {
        tabs: $from.node(depth - 1),
        tabsPos: $from.before(depth - 1),
        tab: $from.node(depth),
        tabPos: $from.before(depth),
        index: $from.index(depth - 1),
      };
    }
  }
  return null;
}

function emptyTab(editor: Editor, title: string): PMNode {
  const { tab, paragraph } = editor.schema.nodes;
  if (!tab || !paragraph) throw new Error("Schéma sans onglets");
  return tab.create({ title }, paragraph.create());
}

/** Position du volet `index` dans les onglets placés à `tabsPos`. */
function tabPosition(tabs: PMNode, tabsPos: number, index: number): number {
  let pos = tabsPos + 1;
  for (let i = 0; i < index; i++) pos += tabs.child(i).nodeSize;
  return pos;
}

/** Volet : le panneau qui s'affiche ou se cache, sans toucher au document. */
class TabView implements NodeView {
  dom: HTMLElement;
  contentDOM: HTMLElement;

  constructor() {
    this.dom = document.createElement("div");
    this.dom.className = "trameo-tab";
    this.dom.dataset.type = "tab";
    this.dom.setAttribute("role", "tabpanel");
    this.contentDOM = this.dom;
  }

  update(node: PMNode) {
    return node.type.name === "tab";
  }

  ignoreMutation(mutation: MutationRecord | { type: "selection"; target: globalThis.Node }) {
    // Les onglets cachent les volets (`data-inactive`) sans changer le document.
    return mutation.type === "attributes" && mutation.target === this.dom;
  }
}

function TabsView({ node, editor, getPos }: NodeViewProps) {
  const [active, setActive] = useState(0);
  const [renaming, setRenaming] = useState<number | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const buttons = useRef<Array<HTMLButtonElement | null>>([]);
  const id = useId();
  const count = node.childCount;
  const current = Math.min(active, count - 1);
  const editable = useEditable(editor);

  // Montre le volet ouvert, cache les autres : à chaque rendu, et quand les volets arrivent
  // dans la page (le contenu est placé après le premier rendu) ou changent de place.
  const apply = useRef(() => {});
  apply.current = () => {
    const holder = root.current?.querySelector(
      ":scope > .trameo-tabs-panels > [data-node-view-content-react]",
    );
    if (!holder) return;
    [...holder.children].forEach((panel, index) => {
      // Pas l'attribut `hidden` : la version imprimable doit pouvoir montrer tous les volets.
      const inactive = index !== current;
      if (panel.hasAttribute("data-inactive") !== inactive)
        panel.toggleAttribute("data-inactive", inactive);
      // Titre lu par la version imprimable (CSS `attr(data-print-title)`).
      const attrs: Record<string, string> = {
        role: "tabpanel",
        id: `${id}-panel-${index}`,
        "aria-labelledby": `${id}-tab-${index}`,
        "data-print-title": tabTitle(node.maybeChild(index)?.attrs, index),
      };
      for (const [name, value] of Object.entries(attrs)) {
        if (panel.getAttribute(name) !== value) panel.setAttribute(name, value);
      }
    });
  };
  useLayoutEffect(() => apply.current());
  useEffect(() => {
    const panels = root.current?.querySelector(":scope > .trameo-tabs-panels");
    if (!panels) return;
    const observer = new MutationObserver(() => apply.current());
    observer.observe(panels, { childList: true, subtree: true });
    apply.current();
    return () => observer.disconnect();
  }, []);

  // Le curseur entre dans un volet caché : ce volet s'ouvre.
  useEffect(() => {
    const follow = () => {
      const pos = getPos();
      if (typeof pos !== "number") return;
      const { $from } = editor.state.selection;
      for (let depth = $from.depth; depth > 0; depth--) {
        if ($from.node(depth).type.name === "tabs" && $from.before(depth) === pos) {
          if (depth < $from.depth) setActive($from.index(depth));
          return;
        }
      }
    };
    editor.on("selectionUpdate", follow);
    return () => {
      editor.off("selectionUpdate", follow);
    };
  }, [editor, getPos]);

  const open = (index: number, focusContent = false) => {
    setActive(index);
    const pos = getPos();
    if (!focusContent || typeof pos !== "number" || !editable) return;
    const inside = TextSelection.near(editor.state.doc.resolve(tabPosition(node, pos, index) + 1));
    editor.chain().focus().setTextSelection(inside.from).run();
  };

  const rename = (index: number, title: string) => {
    setRenaming(null);
    const pos = getPos();
    if (typeof pos !== "number") return;
    const value = title.trim();
    const at = tabPosition(node, pos, index);
    if ((textOf(node.child(index).attrs.title) ?? "") === value) return;
    editor.view.dispatch(editor.state.tr.setNodeAttribute(at, "title", value || null));
  };

  const onKeyDown = (event: KeyboardEvent<HTMLButtonElement>, index: number) => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
    let next: number | null = null;
    if (move !== undefined) next = (index + move + count) % count;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = count - 1;
    else if (event.key === "F2" && editable) {
      event.preventDefault();
      setRenaming(index);
      return;
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      open(index, true);
      return;
    }
    if (next === null) return;
    event.preventDefault();
    setActive(next);
    buttons.current[next]?.focus();
  };

  return (
    <NodeViewWrapper className="trameo-tabs" data-type="tabs" ref={root}>
      <div className="trameo-tabs-bar" contentEditable={false}>
        <div role="tablist" aria-label="Onglets" className="trameo-tabs-list">
          {Array.from({ length: count }, (_, index) => {
            const attrs = node.child(index).attrs;
            const title = tabTitle(attrs, index);
            const icon = textOf(attrs.icon);
            if (renaming === index) {
              return (
                <input
                  // biome-ignore lint/suspicious/noArrayIndexKey: un volet n'a pas d'identifiant.
                  key={index}
                  className="trameo-tabs-rename"
                  aria-label="Titre de l'onglet"
                  defaultValue={textOf(attrs.title) ?? ""}
                  placeholder={`Onglet ${index + 1}`}
                  // biome-ignore lint/a11y/noAutofocus: le champ s'ouvre pour renommer.
                  autoFocus
                  onBlur={(event) => rename(index, event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      rename(index, event.currentTarget.value);
                      buttons.current[index]?.focus();
                    } else if (event.key === "Escape") {
                      event.preventDefault();
                      setRenaming(null);
                    }
                  }}
                />
              );
            }
            return (
              <button
                // biome-ignore lint/suspicious/noArrayIndexKey: un volet n'a pas d'identifiant.
                key={index}
                ref={(el) => {
                  buttons.current[index] = el;
                }}
                type="button"
                role="tab"
                id={`${id}-tab-${index}`}
                aria-selected={index === current}
                aria-controls={`${id}-panel-${index}`}
                tabIndex={index === current ? 0 : -1}
                className="trameo-tabs-tab"
                title={editable ? "Double-clic ou F2 pour renommer" : undefined}
                onClick={() => open(index)}
                onDoubleClick={() => editable && setRenaming(index)}
                onKeyDown={(event) => onKeyDown(event, index)}
              >
                {icon && <IconGlyph icon={icon} size={14} />}
                <span>{title}</span>
              </button>
            );
          })}
        </div>
        {editable && count < MAX_TABS && (
          <button
            type="button"
            className="trameo-tabs-add"
            title="Ajouter un onglet"
            aria-label="Ajouter un onglet"
            onClick={() => {
              const pos = getPos();
              if (typeof pos === "number") editor.chain().focus().addTab({ tabsPos: pos }).run();
            }}
          >
            <Plus size={14} />
          </button>
        )}
      </div>
      <NodeViewContent className="trameo-tabs-panels" />
    </NodeViewWrapper>
  );
}

export const Tab = Node.create({
  name: "tab",
  content: "block+",
  isolating: true,
  defining: true,
  addAttributes() {
    const text = (name: string) => ({
      default: null,
      parseHTML: (element: HTMLElement) => textOf(element.getAttribute(`data-${name}`)),
      renderHTML: (attributes: Record<string, unknown>) =>
        textOf(attributes[name]) ? { [`data-${name}`]: attributes[name] } : {},
    });
    return { title: text("title"), icon: text("icon") };
  },
  parseHTML: () => [{ tag: 'div[data-type="tab"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, { "data-type": "tab", class: "trameo-tab", role: "tabpanel" }),
    0,
  ],
  addNodeView() {
    return () => new TabView();
  },
});

export const Tabs = Node.create({
  name: "tabs",
  group: "block",
  content: "tab+",
  defining: true,
  isolating: true,
  parseHTML: () => [{ tag: 'div[data-type="tabs"]' }],
  renderHTML: ({ HTMLAttributes }) => [
    "div",
    mergeAttributes(HTMLAttributes, { "data-type": "tabs", class: "trameo-tabs" }),
    0,
  ],
  addNodeView: () => ReactNodeViewRenderer(TabsView),
  addCommands() {
    return {
      insertTabs:
        () =>
        ({ editor, state, tr, dispatch }) => {
          const type = state.schema.nodes.tabs;
          if (!type) return false;
          const node = type.create(null, [
            emptyTab(editor as Editor, "Onglet 1"),
            emptyTab(editor as Editor, "Onglet 2"),
          ]);
          const { $from } = state.selection;
          const depth = $from.depth;
          if (depth < 1) return false;
          const block = $from.parent;
          const start = $from.before(depth);
          const replace = block.isTextblock && block.content.size === 0;
          const at = replace ? start : $from.after(depth);
          if (!dispatch) return true;
          if (replace) tr.replaceWith(start, start + block.nodeSize, node);
          else tr.insert(at, node);
          tr.setSelection(TextSelection.near(tr.doc.resolve(at + 3)));
          tr.scrollIntoView();
          return true;
        },
      addTab:
        (options = {}) =>
        ({ editor, state, tr, dispatch }) => {
          let tabs: PMNode | null | undefined;
          let tabsPos: number;
          let at: number;
          if (options.tabsPos !== undefined) {
            tabsPos = options.tabsPos;
            tabs = state.doc.nodeAt(tabsPos);
            if (tabs?.type.name !== "tabs") return false;
            at = tabsPos + tabs.nodeSize - 1;
          } else {
            const place = around(state);
            if (!place) return false;
            ({ tabs, tabsPos } = place);
            at = place.tabPos + place.tab.nodeSize;
          }
          if (tabs.childCount >= MAX_TABS) return false;
          if (!dispatch) return true;
          tr.insert(at, emptyTab(editor as Editor, `Onglet ${tabs.childCount + 1}`));
          tr.setSelection(TextSelection.near(tr.doc.resolve(at + 2)));
          return true;
        },
      moveTab:
        (direction) =>
        ({ state, tr, dispatch }) => {
          const place = around(state);
          if (!place) return false;
          const target = place.index + direction;
          if (target < 0 || target >= place.tabs.childCount) return false;
          if (!dispatch) return true;
          const offset = state.selection.from - place.tabPos;
          tr.delete(place.tabPos, place.tabPos + place.tab.nodeSize);
          const at = tabPosition(tr.doc.nodeAt(place.tabsPos) as PMNode, place.tabsPos, target);
          tr.insert(at, place.tab);
          tr.setSelection(TextSelection.near(tr.doc.resolve(at + offset)));
          return true;
        },
      deleteTab:
        () =>
        ({ state, tr, dispatch }) => {
          const place = around(state);
          if (!place) return false;
          if (!dispatch) return true;
          if (place.tabs.childCount > 1) {
            tr.delete(place.tabPos, place.tabPos + place.tab.nodeSize);
            const remaining = tr.doc.nodeAt(place.tabsPos);
            const last = place.tabsPos + (remaining?.nodeSize ?? 2) - 2;
            const target = Math.min(place.tabPos, last);
            tr.setSelection(TextSelection.near(tr.doc.resolve(target)));
            return true;
          }
          tr.replaceWith(place.tabsPos, place.tabsPos + place.tabs.nodeSize, place.tab.content);
          tr.setSelection(TextSelection.near(tr.doc.resolve(place.tabsPos + 1)));
          return true;
        },
      unwrapTabs:
        () =>
        ({ state, tr, dispatch }) => {
          const place = around(state);
          const { heading } = state.schema.nodes;
          if (!place || !heading) return false;
          if (!dispatch) return true;
          const blocks: PMNode[] = [];
          place.tabs.forEach((tab, _offset, index) => {
            blocks.push(
              heading.create({ level: 3 }, state.schema.text(tabTitle(tab.attrs, index))),
            );
            tab.forEach((child) => {
              blocks.push(child);
            });
          });
          tr.replaceWith(place.tabsPos, place.tabsPos + place.tabs.nodeSize, blocks);
          tr.setSelection(TextSelection.near(tr.doc.resolve(place.tabsPos + 1)));
          return true;
        },
    };
  },
});

function tool(
  id: string,
  title: string,
  icon: ToolbarItem["icon"],
  run: (editor: Editor) => void,
): ToolbarItem {
  return { id, title, icon, run, isActive: () => false };
}

const tabTools: readonly ToolbarItem[] = [
  tool("tab-add", "Ajouter un onglet après celui-ci", FolderPlus, (e) =>
    e.chain().focus().addTab().run(),
  ),
  tool("tab-left", "Déplacer l'onglet vers la gauche", ArrowLeftToLine, (e) =>
    e.chain().focus().moveTab(-1).run(),
  ),
  tool("tab-right", "Déplacer l'onglet vers la droite", ArrowRightToLine, (e) =>
    e.chain().focus().moveTab(1).run(),
  ),
  tool("tab-unwrap", "Retirer les onglets (garder le contenu)", Rows3, (e) =>
    e.chain().focus().unwrapTabs().run(),
  ),
  tool("tab-delete", "Supprimer l'onglet et son contenu", Trash2, (e) =>
    e.chain().focus().deleteTab().run(),
  ),
];

function tabMarkdown(tab: BlockNode, index: number, ctx: MarkdownContext): string {
  const body = ctx.blocks(tab.content);
  const head = `<details${index === 0 ? " open" : ""}>\n<summary>${ctx.escape(tabTitle(tab.attrs, index))}</summary>`;
  return body === "" ? `${head}\n\n</details>` : `${head}\n\n${body}\n\n</details>`;
}

export const tabs: BlockDefinition = {
  type: "tabs",
  version: 1,
  extensions: [Tabs],
  toMarkdown: (node, ctx) =>
    (node.content ?? []).map((tab, index) => tabMarkdown(tab, index, ctx)).join("\n\n"),
  plainText: (node, ctx) =>
    (node.content ?? [])
      .map((tab, index) =>
        [tabTitle(tab.attrs, index), ...(tab.content ?? []).map((c) => ctx.text(c))].join("\n"),
      )
      .join("\n"),
  contextToolbar: { label: "Onglets", items: tabTools },
  slash: [
    {
      id: "tabs",
      command: "tabs",
      title: "Onglets",
      description: "Plusieurs volets, un seul visible à la fois",
      keywords: ["onglets", "tabs", "volets", "panneaux", "mise en page"],
      icon: FolderPlus,
      group: "Autres blocs",
      run: (editor, range) => editor.chain().focus().deleteRange(range).insertTabs().run(),
    },
  ],
};

export const tab: BlockDefinition = {
  type: "tab",
  version: 1,
  extensions: [Tab],
  toMarkdown: (node, ctx) => ctx.blocks(node.content),
};

export const tabBlocks: readonly BlockDefinition[] = [tabs, tab];
