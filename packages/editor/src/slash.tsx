/**
 * "/" menu: typing "/" offers the blocks of all the installed modules.
 */
import { type Editor, Extension } from "@tiptap/core";
import { PluginKey } from "@tiptap/pm/state";
import { ReactRenderer } from "@tiptap/react";
import Suggestion, {
  exitSuggestion,
  type SuggestionKeyDownProps,
  type SuggestionProps,
} from "@tiptap/suggestion";
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from "react";
import type { SlashItem } from "./contract.ts";
import { shown } from "./entries.ts";
import { isCaption } from "./extensions.ts";
import { t } from "./i18n.ts";
import { type TemplateHost, templateSlashItems } from "./templates.ts";

export const slashPluginKey = new PluginKey("trameoSlash");

function fold(text: string): string {
  return text
    .normalize("NFD")
    .replace(/\p{Diacritic}/gu, "")
    .toLowerCase();
}

/**
 * Accent-insensitive filter. The English command wins (exact, then prefix), then the
 * title (start, then a word, then anywhere), then the keywords. Titles and keywords are
 * matched in the reader's language and in English.
 */
export function filterSlashItems(items: readonly SlashItem[], query: string): SlashItem[] {
  const q = fold(query.trim());
  if (!q) return [...items];
  const scored: Array<[number, number, SlashItem]> = [];
  items.forEach((item, index) => {
    const command = item.command.toLowerCase();
    const titles = [...new Set([shown(item, item.title), item.title])].map(fold);
    const keywords = (item.keywords ?? []).flatMap((k) => [shown(item, k), k]).map(fold);
    if (command === q) scored.push([0, index, item]);
    else if (command.startsWith(q)) scored.push([1, index, item]);
    // The title beats the keywords: "colonnes" offers "2 colonnes" before "Tableau"
    // (keyword "colonnes").
    else if (titles.some((title) => title.startsWith(q))) scored.push([2, index, item]);
    else if (titles.some((title) => title.split(/\s+/).some((word) => word.startsWith(q))))
      scored.push([3, index, item]);
    else if (titles.some((title) => title.includes(q))) scored.push([4, index, item]);
    else if (keywords.some((k) => k.includes(q))) scored.push([5, index, item]);
  });
  return scored.sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(([, , item]) => item);
}

interface MenuHandle {
  onKeyDown(event: KeyboardEvent): boolean;
}

type MenuProps = SuggestionProps<SlashItem, SlashItem>;

const SlashMenu = forwardRef<MenuHandle, MenuProps>(function SlashMenu(
  { items, command, query },
  ref,
) {
  const [active, setActive] = useState(0);
  const list = useRef<HTMLDivElement>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: back to the top on every search.
  useEffect(() => setActive(0), [query]);
  useEffect(() => {
    list.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active]);

  useImperativeHandle(ref, () => ({
    onKeyDown(event) {
      if (items.length === 0) return false;
      if (event.key === "ArrowDown") {
        setActive((i) => (i + 1) % items.length);
        return true;
      }
      if (event.key === "ArrowUp") {
        setActive((i) => (i - 1 + items.length) % items.length);
        return true;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        const item = items[active];
        if (item) command(item);
        return true;
      }
      return false;
    },
  }));

  if (items.length === 0) {
    return (
      <div className="trameo-slash trameo-slash-empty">
        {t("No block matches “{{query}}”", { query })}
      </div>
    );
  }
  let lastGroup: string | undefined;
  return (
    <div ref={list} className="trameo-slash" role="listbox" aria-label={t("Insert a block")}>
      {items.map((item, index) => {
        const header = item.group !== lastGroup && !query ? item.group : undefined;
        lastGroup = item.group;
        const Icon = item.icon;
        return (
          <div key={item.id} className="trameo-slash-row">
            {header && <div className="trameo-slash-group">{shown(item, header)}</div>}
            <div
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
                {Icon ? <Icon size={18} strokeWidth={1.75} /> : null}
              </span>
              <span className="trameo-slash-text">
                <span className="trameo-slash-title">{shown(item, item.title)}</span>
                {item.description && (
                  <span className="trameo-slash-description">{shown(item, item.description)}</span>
                )}
              </span>
              <span className="trameo-slash-command" aria-hidden>
                /{item.command}
              </span>
            </div>
          </div>
        );
      })}
    </div>
  );
});

export interface SlashOptions {
  items: readonly SlashItem[];
  /** Templates of the workspace, inserted from the menu (#19). */
  templates: TemplateHost | null;
}

declare module "@tiptap/core" {
  interface Storage {
    trameoSlash: { templates: TemplateHost | null };
  }
}

export const SlashCommand = Extension.create<SlashOptions>({
  name: "trameoSlash",
  addOptions() {
    return { items: [], templates: null };
  },
  addStorage() {
    return { templates: this.options.templates };
  },
  addProseMirrorPlugins() {
    return [
      Suggestion<SlashItem, SlashItem>({
        editor: this.editor,
        pluginKey: slashPluginKey,
        char: "/",
        placement: "bottom-start",
        offset: { mainAxis: 6 },
        allow: ({ state, range }) => {
          const parent = state.doc.resolve(range.from).parent;
          // No blocks in a caption or in code.
          return parent.type.spec.code !== true && !isCaption(parent.type.spec);
        },
        items: ({ query, editor }) =>
          filterSlashItems(
            [...this.options.items, ...templateSlashItems(this.options.templates)].filter(
              (item) => item.isAvailable?.(editor) ?? true,
            ),
            query,
          ).slice(0, 30),
        command: ({ editor, range, props }) => props.run(editor, range),
        render: () => {
          let renderer: ReactRenderer<MenuHandle, MenuProps> | null = null;
          let unmount: (() => void) | null = null;
          return {
            onStart: (props) => {
              renderer = new ReactRenderer(SlashMenu, {
                props,
                editor: props.editor,
                className: "trameo-suggestion",
              });
              unmount = props.mount(renderer.element as HTMLElement);
            },
            onUpdate: (props) => renderer?.updateProps(props),
            onKeyDown: ({ event, view }: SuggestionKeyDownProps) => {
              if (event.key === "Escape") {
                exitSuggestion(view, slashPluginKey);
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

/** The templates offered by an editor's slash menu: a synced block inside it offers them too. */
export function templateHostOf(editor: Editor): TemplateHost | null {
  return editor.storage.trameoSlash?.templates ?? null;
}
