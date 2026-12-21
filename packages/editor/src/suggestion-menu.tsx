/**
 * What the suggestion menus share (#569): the slash menu, mentions, page links and the
 * mentions of comments. Arrow keys move the choice, Enter or Tab takes it, Escape closes.
 */
import type { PluginKey } from "@tiptap/pm/state";
import { ReactRenderer } from "@tiptap/react";
import {
  exitSuggestion,
  type SuggestionKeyDownProps,
  type SuggestionOptions,
  type SuggestionProps,
} from "@tiptap/suggestion";
import {
  type ComponentType,
  type ForwardedRef,
  type RefAttributes,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from "react";

export interface MenuHandle {
  onKeyDown(event: KeyboardEvent): boolean;
}

/**
 * The keyboard of a menu over `choices`: the active one, back to the first on every
 * search, kept in view inside `list` (its options carry `data-index`).
 */
export function useSuggestionMenu<T>(
  choices: readonly T[],
  query: string,
  command: (item: T) => void,
  ref: ForwardedRef<MenuHandle>,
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
  return { active, setActive, list };
}

/**
 * The `render` of a suggestion that shows `Menu` with the props `propsOf` makes, and
 * closes on Escape.
 */
export function suggestionMenu<I, S, P extends object>(
  Menu: ComponentType<P & RefAttributes<MenuHandle>>,
  key: PluginKey,
  propsOf: (props: SuggestionProps<I, S>) => P,
): NonNullable<SuggestionOptions<I, S>["render"]> {
  return () => {
    let renderer: ReactRenderer<MenuHandle, P> | null = null;
    let unmount: (() => void) | null = null;
    return {
      onStart: (props) => {
        renderer = new ReactRenderer(Menu, {
          props: propsOf(props),
          editor: props.editor,
          className: "trameo-suggestion",
        });
        unmount = props.mount(renderer.element as HTMLElement);
      },
      onUpdate: (props) => renderer?.updateProps(propsOf(props)),
      onKeyDown: ({ event, view }: SuggestionKeyDownProps) => {
        if (event.key === "Escape") {
          exitSuggestion(view, key);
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
  };
}
