/**
 * Error boundaries smaller than the window (#573): a part of the interface that fails to
 * draw shows a short notice in its place, and the rest stays usable.
 */
import {
  NodeViewWrapper,
  type ReactNodeViewProps,
  ReactNodeViewRenderer,
  type ReactNodeViewRendererOptions,
} from "@tiptap/react";
import { Component, type ComponentType, type ErrorInfo, type ReactNode } from "react";
import { useEditorT } from "./i18n.ts";

type BoundaryProps = {
  children: ReactNode;
  /** What is shown instead; `retry` draws the children again. */
  fallback: (error: Error, retry: () => void) => ReactNode;
  /** A change of this value (another page, a new node) draws the children again. */
  resetKey?: unknown;
  /** Named in the console with the error. */
  label?: string;
};

export class ErrorBoundary extends Component<BoundaryProps, { error: Error | null }> {
  override state: { error: Error | null } = { error: null };

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error : new Error(String(error)) };
  }

  override componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error(
      `Trameo could not draw ${this.props.label ?? "a part"}`,
      error,
      info.componentStack,
    );
  }

  override componentDidUpdate(previous: BoundaryProps) {
    if (this.state.error && !Object.is(previous.resetKey, this.props.resetKey)) this.retry();
  }

  retry = () => this.setState({ error: null });

  override render() {
    const { error } = this.state;
    return error ? this.props.fallback(error, this.retry) : this.props.children;
  }
}

/** The notice of a block that cannot be drawn: the rest of the page stays editable. */
function BrokenBlock({ inline, retry }: { inline: boolean; retry: () => void }) {
  const t = useEditorT();
  return (
    <NodeViewWrapper
      as={inline ? "span" : "div"}
      contentEditable={false}
      role="alert"
      className={`${inline ? "inline-flex" : "my-1 flex"} items-center gap-2 rounded-md border border-dashed border-border px-2 py-1 text-[12px] text-fg-muted`}
    >
      {t("This block could not be shown.")}
      <button type="button" className="underline hover:text-fg" onClick={retry}>
        {t("Retry")}
      </button>
    </NodeViewWrapper>
  );
}

// biome-ignore lint/suspicious/noExplicitAny: the views of every kind of element
type AnyView = ComponentType<ReactNodeViewProps<any>>;
/** The guarded views made so far, inline and as blocks. */
const guarded = { inline: new WeakMap<AnyView, AnyView>(), block: new WeakMap<AnyView, AnyView>() };

/** `view` inside an error boundary, drawn again when its node changes. */
export function guardedNodeView<T>(
  view: ComponentType<ReactNodeViewProps<T>>,
  inline = false,
): ComponentType<ReactNodeViewProps<T>> {
  const made = inline ? guarded.inline : guarded.block;
  const known = made.get(view);
  if (known) return known;
  const View = view;
  // biome-ignore lint/correctness/noComponentHookFactories: made once per view (the maps above)
  function Guarded(props: ReactNodeViewProps<T>) {
    return (
      <ErrorBoundary
        label={`the block “${props.node.type.name}”`}
        resetKey={props.node}
        fallback={(_, retry) => <BrokenBlock inline={inline} retry={retry} />}
      >
        <View {...props} />
      </ErrorBoundary>
    );
  }
  Guarded.displayName = `Guarded(${view.displayName ?? view.name ?? "NodeView"})`;
  made.set(view, Guarded);
  return Guarded;
}

/**
 * TipTap's `ReactNodeViewRenderer`, with the view inside an error boundary (#573): every
 * block of Trameo and of the modules is drawn through it.
 */
export function nodeView<T = HTMLElement>(
  view: ComponentType<ReactNodeViewProps<T>>,
  options?: Partial<ReactNodeViewRendererOptions>,
) {
  return ReactNodeViewRenderer(guardedNodeView(view, options?.as === "span"), options);
}
